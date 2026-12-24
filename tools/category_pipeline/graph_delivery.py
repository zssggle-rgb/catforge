"""Stage immutable graph packages, switch their current entries and independently read them back."""
from dataclasses import dataclass
import json
from pathlib import Path
import sys
from typing import Callable

from graph_stage import confirm_delivery
from run import write_state
from stages import CODE

sys.path.insert(0, str(CODE / "tools/common_claim_graph"))
from common import activate, projection_config, read, read_archive, require
from lookup import check_directions
from publish import Brain, Target, deliver, hash_of, literal, load_config


def verified_pointer(work, key, brain_id, snapshot):
    """A repaired stage supersedes the original only with its own accepted manifest."""
    original = read(work / (key + "-verify.json"))
    receipt = original
    if key == "claims" and (work / "claims-evidence-verify.json").is_file():
        receipt = read(work / "claims-evidence-verify.json")
        acceptance = read(work / "acceptance-report.json")
        require(acceptance["status"] == "passed" and receipt["current_entry"] == original["current_entry"]
                and receipt["manifest_sha256"] == acceptance["live_graphs"][key]["manifest_sha256"],
                "修订卖点与总验收不符")
    manifest = read(Path(receipt["package"]) / "manifest.json")
    require(receipt["status"] == "verified" and receipt["is_current"] is True
            and receipt["brain_id"] == brain_id and manifest["scope"]["snapshot"] == snapshot
            and hash_of(manifest) == receipt["manifest_sha256"], key + " 上游回执不符")
    return receipt["current_entry"], receipt["manifest_sha256"]


@dataclass(frozen=True)
class Release:
    work: Path
    target: Path
    package: Path
    manifest_sha256: str
    options: dict
    scope: dict
    brain_id: str

    def open(self):
        target = Target.load(self.target)
        fc, _ = load_config(self.work / "fact-config.json")
        cfg = projection_config(fc, self.options)
        require(target.expected_brain_id == self.brain_id and target.name == fc["publish"]["expected_target_name"]
                and target.source == fc["publish"]["source_id"], "目标脑与批准实例不一致")
        _, _, manifest, graph, _ = read_archive(self.scope, self.options, cfg, self.package)
        require(hash_of(manifest) == self.manifest_sha256 and manifest["scope"] == self.scope,
                "图包与批准清单不一致")
        return cfg, manifest, graph


def current_state(brain, source, slug):
    raw = brain.sql("select json_build_array(compiled_truth,deleted_at) from pages "
                    f"where source_id={literal(source)} and slug={literal(slug)}")
    if not raw:
        return None
    body, deleted = json.loads(raw)
    require(not deleted, "当前图入口已撤回")
    return json.loads(body.strip().split("\n\n")[-1])


def check_inputs(brain, graph, manifest):
    for slug, expected in manifest["upstream"].items():
        current = current_state(brain, graph.source, slug)
        require(current and current["manifest_sha256"] == expected, f"上游图版本已改变 {slug}")
    slug = "sources/" + manifest["scope"]["project_id"] + "-" + manifest["graph"] + "-current"
    current = current_state(brain, graph.source, slug)
    if current and current["batch"] == manifest["batch_key"]:
        require(current["manifest_sha256"] == hash_of(manifest), "同一版本的当前图摘要不同")
    else:
        require((current["batch"] if current else None) == manifest["previous"], "图谱前序版本已改变")
    return current


def deliver_one(phase, release, reconcile):
    require(phase in ("stage", "activate", "verify"), "未知发布阶段")
    cfg, manifest, graph = release.open()
    graph.example = [graph.root, next(b for a, b, _ in graph.links if a == graph.root and b in graph.pages)]

    def ready(brain, client):
        check_inputs(brain, graph, manifest)

    def checked(brain, client, projection):
        directions = check_directions(brain, projection)
        metrics = reconcile(brain, projection, manifest, read(release.package / "review.json"))
        check_inputs(brain, graph, manifest)
        state = {}
        if phase != "stage":
            state = activate(brain, client, projection, cfg, manifest, phase == "activate")
            require(state["is_current"], "图谱未生效")
        return dict(state, phase=phase, directions=directions, **metrics)

    return deliver("publish" if phase == "stage" else "verify", cfg, manifest, graph,
                   release.target, checked, before_verify=ready)


def preview(release):
    _, manifest, graph = release.open()
    brain = Brain(Target.load(release.target))
    require(brain.preflight()["action"] == "reuse", "发布目标未就绪")
    current = check_inputs(brain, graph, manifest)
    return dict(graph=manifest["graph"], prior=current["batch"] if current else None,
                candidate=manifest["batch_key"], manifest=release.manifest_sha256)


def deliver_all(releases, folder, reconcile: Callable, *, verify_only=False):
    """Finish staging every category before activating any. Resume via immutable version keys."""
    require(releases, "发布清单为空")
    results = {}
    for phase in (("verify",) if verify_only else ("stage", "activate", "verify")):
        for code, release in releases.items():
            receipt = deliver_one(phase, release, reconcile)
            require(receipt["status"] == "verified" and receipt["manifest_sha256"] == release.manifest_sha256
                    and receipt["brain_id"] == release.brain_id and (phase == "stage" or
                    (receipt["is_current"] and not receipt["pages_missing_before"]
                     and not receipt["links_missing_before"])), "正式图谱回读与登记版本不一致")
            if phase == "verify":
                confirm_delivery(read(folder / (code + "-activate.json")), receipt)
            write_state(folder / (code + "-" + phase + ".json"), receipt)
            print(phase, code, receipt["manifest_sha256"], flush=True, file=sys.stderr)
            results[code] = receipt
    return results
