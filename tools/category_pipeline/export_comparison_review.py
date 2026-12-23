"""Export compact, anonymous review input from one authorised service snapshot."""
import argparse
import json
from pathlib import Path


def export(snapshot):
    from catforge_gtm.category_recheck import candidates

    pack = snapshot.category_pack
    jobs = []
    for key, question, ref in candidates(pack.cards, pack.differences):
        a, b = ref["left"]["sku"], ref["right"]["sku"]
        if a not in snapshot.catalog.grant.own or b not in pack.cards[a]["tracking"]:
            continue
        jobs.append([key, question, ref["left"]["text"], ref["right"]["text"]])
    return dict(category_code=snapshot.scope.category_code, project_id=snapshot.scope.project_id,
                version=pack.edition, manifest=pack.digest, jobs=jobs)


if __name__ == "__main__":
    from catforge_gtm.category_pack import bind
    from catforge_gtm.release import load_release

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("digest")
    args = parser.parse_args()
    print(json.dumps(export(bind(load_release(args.release), args.manifest, args.digest)), ensure_ascii=False))
