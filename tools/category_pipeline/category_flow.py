"""Re-run the existing category orders from a sealed material change. No release permissions."""
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
import os
import subprocess
import sys

from intake import identifier, read, require
from recompute_evidence import Frozen
from run import digest, write_state


ORDERS = ("intake", "claim_order", "need_order", "chain_order", "comparison_order", "field_order",
          "peer_order", "role_evidence_order", "reason_order", "role_facts_order", "role_core_order",
          "role_diff_order", "driver_basis_order", "role_emerging_order", "snapshot_order")
LAYERS = ("intake", "claims", "needs", "chain", "comparison", "purposes", "peers", "grounding",
          "comparisons", "facts", "roles", "differences", "basis", "emerging", "snapshots")
STEPS = ("0", "1", "2", "3", "4", "5", "6", "07", "7", "8", "9", "10", "11", "12", "13", "14")
STAGES = ["f0"] + [key + step for step in STEPS[1:] for key in ("p", "f")]


def ref(path):
    return dict(path=str(path), sha256=digest(path))


def stage_id(name, stage, program, cache):
    # A re-planned stage needs its own order and acknowledgement in the shared
    # workspace. Requests can still be reused only through the pinned index.
    suffix = "-" + program[:12] + "-" + digest(cache)[:12] if cache.is_file() else ""
    return identifier(name + "-" + stage + suffix)


def store(path, value):
    if not path.exists():
        write_state(path, value)
    require(read(path) == value, "Stage input changed. Start a new candidate.")


def prior_responses(head):
    """Pin only intact replies from the preceding signed run of this stage."""
    from claim_order import usage
    manifest = read(head)
    folder = head.parent / "calls"
    if not folder.exists():
        return {}
    require(not folder.is_symlink() and usage(folder) == manifest["usage"],
            "Prior request accounting changed")
    pins = {}
    from run import fingerprint
    for file in sorted(folder.glob("*.json")):
        require(not file.is_symlink(), "Unbound model response")
        pin = ref(file)
        entry = read(file, pin["sha256"])
        if "answer" in entry and "error" not in entry:
            require(file.stem == entry["prompt"] and fingerprint(entry["answer"]) == entry["sha256"],
                    "Prior response changed")
            pins[file.stem] = pin
    return pins


@dataclass
class Job:
    root: Path
    home: Path
    source: Frozen
    name: str
    commit: str

    @classmethod
    def load(cls, root, home, commit):
        cfg = read(root / "job.json")
        source = Frozen(Path(cfg["graph"]["path"]), cfg["graph"]["sha256"])
        require(source.scope["category_code"] == cfg["category"] == root.name
                and digest(root / "facts-check.json") == cfg["control"], "Invalid category or fact proof")
        return cls(root, home, source, identifier(read(root / "deployment.json")["run_id"]), commit)

    def folder(self, stage):
        require(stage in STAGES, "Invalid step")
        return self.root / "cat" / stage

    def manifest(self, stage):
        path = self.folder(stage)
        return path / LAYERS[int(stage[1:])] / identifier(read(path / "plan.json")["run_id"]) / "manifest.json"

    def prior(self, stage):
        i = int(stage[1:])
        if i == 14:
            head = Path(read(self.root / "job.json")["graph"]["path"]).with_name("manifest.json")
        else:
            head = Path(self.source.assets[LAYERS[i]]["manifest"])
        m = read(head)
        plan = read(head.parents[2] / "plan.json", m["order"]["plan_sha256"])
        if stage[0] == "p":
            proof = read(Path(plan["pilot"]["path"]), plan["pilot"]["sha256"])
            head = Path(proof["manifest"])
            m = read(head, proof["sha256"])
            require(proof["decision"] == "pass" and m["order"]["stage"] == "pilot", "Missing signed panel")
            plan = read(head.parents[2] / "plan.json", m["order"]["plan_sha256"])
        return plan, head

    def config(self, stage):
        prefix, number = stage[0], stage[1:]
        i = int(number)
        module = import_module(ORDERS[i])
        dep = read(self.root / "deployment.json")
        keys = sorted(row["sku"] for row in dep["scope"])
        program = module.program_hash()
        cache = self.root / "resume" / (stage + ".json")
        cfg = dict(action=module.ACTION, run_id=stage_id(self.name, stage, program, cache),
                   program_sha256=program)
        if not i:
            report = self.root / "candidates" / self.name / "report.json"
            require(read(report)["finished"] and set(read(self.root / "verify.json")) == set(keys),
                    "SKU independent replay incomplete")
            scope = {k: self.source.scope[k] for k in ("project_id", "category_code", "version")}
            scope["fact_snapshot"] = read(self.root / "input/facts/manifest.json")["batch_key"]
            return dict(cfg, source=str(self.root), source_run=self.name, report_sha256=digest(report),
                        scope=scope, excluded={})
        old, head = self.prior(stage)
        cfg["skus"] = old["skus"] if prefix == "p" else keys
        if prefix == "f":
            cfg["pilot"] = ref(self.folder("p" + number) / "independent.json")
        if i >= 7:
            cfg["commit"] = self.commit
        if i < 4:
            cfg.update(model=dep["engine"], workers=old["workers"])

        def bind(key, idx, pin):
            previous = "f" + str(idx)
            path = self.folder(previous) / "plan.json"
            cfg.update({key: str(path), key + "_sha256": digest(path), pin: digest(self.manifest(previous))})

        if i in (1, 2):
            cfg.update(manifest=str(self.manifest("f0")), manifest_sha256=digest(self.manifest("f0")),
                       size=old["size"])
            if i == 1:
                cfg["model_dir"] = str(self.home / "runtime/claim-model")
            else:
                cfg.update(claims_manifest=str(self.manifest("f1")), claims_sha256=digest(self.manifest("f1")))
                if cache.exists():
                    cfg["resume_calls"] = read(cache)
        elif i == 3:
            bind("needs", 2, "report_sha256")
            metrics, facts = self.root / "metrics.json", self.root / "input/facts/manifest.json"
            market = dict(old["config"]["market"], periods=read(metrics)["weeks"])
            cfg.update(facts=str(facts), facts_sha256=digest(facts), metrics=str(metrics),
                       metrics_sha256=digest(metrics), config=dict(old["config"], market=market))
            if cache.exists():
                cfg["resume_calls"] = read(cache)
        elif i == 4:
            bind("baseline", 3, "manifest_sha256")
            size = len(read(self.manifest("f3").with_name("values.json"))["drivers"])
            cfg.update(budget=module.budget_ceiling(size), workers=old["workers"])
            archived = self.root / "resume" / "p4.json"
            if archived.exists():
                pin = read(archived)
                path = Path(pin["path"])
                prior = read(path, pin["sha256"])
                require(all(prior[k] == cfg[k] for k in ("baseline_sha256", "manifest_sha256")),
                        "Mismatched comparison source")
                calls = path.parent / "comparison" / identifier(prior["run_id"]) / "calls"
                files = list(calls.glob("*.json"))
                cfg["budget"] -= sum(not read(p).get("reused") for p in files)
                if prefix == "p":
                    cfg["prior"] = {p.stem: ref(p) for p in files if "answer" in read(p)}
        elif i == 5:
            bind("evidence_plan", 4, "evidence_manifest_sha256")
            cfg.update(budget=module.budget_ceiling(len(keys)), workers=old["workers"])
            archive = self.root / "resume"
            if (archive / "p5").exists():
                for phase in ("p5", "f5"):
                    prior = read(archive / phase / "plan.json")
                    require(prior["evidence_manifest_sha256"] == cfg["evidence_manifest_sha256"]
                            and prior["evidence_plan_sha256"] == cfg["evidence_plan_sha256"],
                            "Mismatched purpose review source")
                    calls = archive / phase / "purposes" / identifier(prior["run_id"]) / "calls"
                    files = list(calls.glob("*.json"))
                    cfg["budget"] -= sum(not read(p).get("reused") for p in files)
                    if phase == stage:
                        cfg["prior"] = {p.stem: ref(p) for p in files if "answer" in read(p)}
        elif i == 6:
            bind("field_plan", 5, "field_manifest_sha256")
            # Category publication calculates once after joining the official market and grants.
            cfg.update(facets=old["facets"], tracking=old["tracking"], board_in_refresh=True)
        elif i == 7:
            bind("peer_plan", 6, "peer_manifest_sha256")
            if number == "7":
                path = self.manifest("f07")
                cfg.update(max_calls=6, reference=dict(manifest=str(path), sha256=digest(path)))
            if cache.exists():
                pin = read(cache)
                path = Path(pin["path"])
                archived = read(path, pin["sha256"])
                require(all(archived[k] == cfg[k] for k in ("peer_plan_sha256", "peer_manifest_sha256", "skus")),
                        "Mismatched evidence replay")
                calls = path.parent / "grounding" / identifier(archived["run_id"]) / "calls"
                # Projection-only repair. Only identical, hash-checked prompts can be reused.
                cfg.update(max_calls=0, prior={p.stem: ref(p) for p in calls.glob("*.json") if "answer" in read(p)})
        elif i <= 12:
            bind("plan", i - 1, "manifest_sha256")
            if i in (8, 11):
                spent = read(self.manifest("p" + number))["budget_used"] if prefix == "f" else 0
                limit = module.MAX_CALLS - spent if prefix == "f" else old["max_calls"]
                cfg.update(batches=min(old["batches"], limit), max_calls=limit)
            if i >= 10:
                cfg["review_sha256"] = digest(self.folder("f" + str(i - 1)) / "independent.json")
        elif i == 13:
            cfg.update(basis=ref(self.folder("f12") / "independent.json"), policy=old["policy"])
        else:
            cfg.update(accepted=ref(self.folder("f13") / "independent.json"))
        if i in (1, 2, 3, 4, 5, 7, 8, 11):
            saved = prior_responses(head)
            if i < 4:
                cfg["approved_calls"] = saved
            else:
                cfg["prior"] = {**saved, **cfg.get("prior", {})}
        return cfg

    def run(self, stage, workspace, agent):
        folder = self.folder(stage)
        folder.mkdir(parents=True, exist_ok=True)
        plan = folder / "plan.json"
        store(plan, self.config(stage))
        i = int(stage[1:])
        script = ORDERS[i] if i else "intake_openclaw"
        command = [sys.executable, "-B", Path(__file__).with_name(script + ".py"),
                   plan, digest(plan), "--agent", agent, "--workspace", workspace]
        if not (folder / "independent.json").exists():
            subprocess.run(command, check=True)
        # The verifier receives no model API credentials and reads the sealed outputs afresh.
        env = {k: v for k, v in os.environ.items() if not k.startswith("DEEPSEEK_")}
        subprocess.run([sys.executable, "-B", Path(__file__).with_name("category_readback.py"),
                        plan, digest(plan), workspace], env=env, check=True)
        print("Verified", stage, digest(self.manifest(stage)), flush=True)


if __name__ == "__main__":
    root, home, commit, end = sys.argv[1:]
    job = Job.load(Path(root), Path(home), commit)
    for stage in STAGES[:STAGES.index(end) + 1]:
        job.run(stage, job.home / "data/openclaw-workspace", job.home / "runtime/openclaw/node_modules/.bin/openclaw")
