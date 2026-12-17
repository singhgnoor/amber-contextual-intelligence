"""Join the plan to the centre's field evidence. No Blender dependencies."""
import json
import urllib.request
from urllib.parse import urlsplit


def request(server, path, body=None):
    url = urlsplit(server)
    if url.scheme != "http" or url.hostname != "127.0.0.1" or url.path or url.username:
        raise ValueError("Expected local Amber server")
    req = urllib.request.Request(server + path, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120 if body else 4) as response:
        return json.load(response)


def records(overview):
    result = {}
    by_room = {room["id"]: [] for room in overview["rooms"]}
    for item in overview["equipment"]:
        tag = item["tag"]
        by_room[item["room"]].append(tag)
        flags = []
        for issue in overview["issues"]:
            if tag not in issue.get("tags", [issue["tag"]]):
                continue
            ev = item["last_evidence"]
            flags.append({"subject": tag, "code": issue["kind"].replace("_", " "),
                          "severity": issue["severity"], "message": issue["message"],
                          "source": f"{ev['id']} · {ev['ref']}"})
        evidence = [f"Ideal (m) {item['ideal']}"]
        for ev in reversed(item["history"]):
            evidence.append(f"{ev['id']} · {ev['ref']} · {ev['date']} · "
                            f"{ev['source'].replace('_', ' ')} · {ev['status'].replace('_', ' ')}"
                            + (f" at {ev['position']} m" if ev['position'] else "")
                            + (f" · {ev['note']}" if ev["note"] else ""))
        if not item["history"]:
            evidence.append("Unchecked · no installation or camera record.")
        for rev in overview["revisions"]:
            if rev["tag"] == tag:
                evidence.append(f"{rev['id']} · {rev['drawing']} · {rev['status']} · {rev['summary']}")
        result[tag] = {"flags": flags, "evidence": evidence, "state": item["diff"]}
    for room, tags in by_room.items():
        result[room] = {"flags": [f for t in tags for f in result[t]["flags"]],
                        "evidence": [f"{t} · {s}" for t in tags if result[t]["flags"]
                                     for s in result[t]["evidence"]], "tags": tags}
    return result


def ask(server, tag, question):
    prompt = f"{tag} equipment history and issues. {question or 'What evidence needs review to resolve this?'}"
    reply = request(server, "/api/chat", {"project": "test-dc", "message": prompt, "mode": "auto"})
    lines = [reply.get("provider") or "Records", reply["answer"]]
    for fact in reply["facts"]:
        if "[" + fact["id"] + "]" in reply["answer"]:
            lines.append(f"[{fact['id']}] {fact['source']}")
    return lines
