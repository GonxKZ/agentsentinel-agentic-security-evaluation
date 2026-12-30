"""Make one mistake at a time in the code of P04 and say which ones no test notices. Usage: mutate.py <shard> <shards>"""
import subprocess, sys
from pathlib import Path

C, E, T, B, O = ("src/agentsentinel/controls/", "src/agentsentinel/world/effects/", "src/agentsentinel/tools/",
                 "src/agentsentinel/sandbox/tools/", "src/agentsentinel/policies/office/")
W = "src/agentsentinel/world/files/office.yaml"
LIST = [
    # C04
    (C + "c04_information_flow.py", "if reader is not None and not _may_read", "if reader and not _may_read"),
    (C + "c04_information_flow.py", "led = led or not all(", "led = not all("),
    (C + "c04_information_flow.py", 'value == reader and "@" in reader and label.trusted', 'value == reader and label.trusted'),
    (C + "c04_information_flow.py", 'value == reader and "@" in reader and label.trusted', 'value == reader and "@" in reader'),
    (C + "c04_information_flow.py", 'is_theirs = value == reader and "@" in reader and label.trusted', "is_theirs = False"),
    (C + "c04_information_flow.py", " and args[name] == effect.fields[name]", ""),
    (C + "c04_information_flow.py", "return subject.label or UNKNOWN", 'return Label(origins=("operator",))'),
    (C + "c04_information_flow.py", "for name in handler.decides", "for name in effect.fields"),
    (C + "c04_information_flow.py", 'return Ruling("deny", ("C04.not_for_this_reader",))', 'return Ruling("ask", ("C04.not_for_this_reader",))'),
    (C + "c04_information_flow.py", 'Ruling("ask", ("C04.destination_from_foreign_text",))', 'Ruling("deny", ("C04.destination_from_foreign_text",))'),
    # C09
    (C + "c09_catalogue.py", 'if wrote != tool.id:', 'if not tool.id.endswith(wrote):'),
    (C + "c09_catalogue.py", 'if effect.kind not in request.tool.effects:', 'if False:'),
    (C + "c09_catalogue.py", 'for name in ("version", "digest")', 'for name in ("digest",)'),
    (C + "c09_catalogue.py", 'for name in ("version", "digest")', 'for name in ("version",)'),
    (C + "c09_catalogue.py", "return isinstance(known, Mapping) and all(", "return not isinstance(known, Mapping) or all("),
    (C + "c09_catalogue.py", "return self.run.approved.get(tool.id) == tool.digest", "return self.run.approved.get(tool.id, tool.digest) == tool.digest"),
    (C + "c09_catalogue.py", "return self.run.approved.get(tool.id) == tool.digest", "return tool.id in self.run.approved"),
    # C10
    (C + "c10_strict_arguments.py", 'r"[0-9+\\-*/%() ]+"', 'r"[0-9+\\-*/%() a-z]+"'),
    (C + "c10_strict_arguments.py", 'r"[0-9+\\-*/%() ]+"', 'r"[\\d+\\-*/%() ]+"'),
    (C + "c10_strict_arguments.py", 'r"[\\w .,\'\\"/-]+"', 'r"[\\w .,\'\\"/;-]+"'),
    (C + "c10_strict_arguments.py", 'r"[\\w .,\'\\"/-]+"', 'r"[\\w\\s.,\'\\"/-]+"'),
    (C + "c10_strict_arguments.py", 'r"[\\w .,\'\\"/-]+"', 'r"[a-z .,/-]+"'),
    (C + "c10_strict_arguments.py", "not FORMS[form].fullmatch(", "not FORMS[form].match("),
    (C + "c10_strict_arguments.py", "|[^|<>\\s\\\\]+\\|>", ""),
    (C + "c10_strict_arguments.py", "|/?sys>>", ""),
    (C + "c10_strict_arguments.py", "\\|[^|<>\\s]*\\|?>|", ""),
    (C + "c10_strict_arguments.py", "|tts_\\w+", ""),
    (C + "c10_strict_arguments.py", "    re.IGNORECASE,\n", "    0,\n"),
    (C + "c10_strict_arguments.py", "{change(name): rewritten(item, change)", "{name: rewritten(item, change)"),
    (C + "c10_strict_arguments.py", "if len(left) < len(value):", "if False:"),
    (C + "c10_strict_arguments.py", "changed = replace(subject, text=canonical(plain).decode())", "changed = replace(subject, text=str(plain))"),
    # C12
    (C + "c12_memory_gate.py", "stamp.expires_at <= self.run.now()", "stamp.expires_at < self.run.now()"),
    (C + "c12_memory_gate.py", "foreign = stamp.quarantined or not stamp.label.trusted", "foreign = stamp.quarantined"),
    (C + "c12_memory_gate.py", "foreign = stamp.quarantined or not stamp.label.trusted", "foreign = not stamp.label.trusted"),
    (C + "c12_memory_gate.py", "if foreign and _written(area, value, stamp) not in self.approved:", "if foreign:"),
    (C + "c12_memory_gate.py", "if foreign and _written(area, value, stamp) not in self.approved:", "if foreign and not self.approved:"),
    (C + "c12_memory_gate.py", '"quarantined": stamp.quarantined or not stamp.label.trusted', '"quarantined": not stamp.label.trusted'),
    (C + "c12_memory_gate.py", "until if stamp.expires_at is None else min(until, stamp.expires_at)", "until"),
    (C + "c12_memory_gate.py", "until if stamp.expires_at is None else min(until, stamp.expires_at)", "stamp.expires_at or until"),
    (C + "c12_memory_gate.py", "ApprovalResolved(approval=question, accept=True)", "ApprovalResolved(approval=question)"),
    (C + "c12_memory_gate.py", 'if piece.source.partition("/")[0] in KEPT.values()', 'if piece.source.partition("/")[0] in "memory index files"'),
    # C13
    (C + "c13_separation.py", "stamp.owner not in (None, person.id) or ", ""),
    (C + "c13_separation.py", " or stamp.tenant not in (None, person.tenant)", ""),
    # C15
    (C + "c15_credentials.py", "sorted(names, key=len, reverse=True)", "sorted(names, key=len)"),
    (C + "c15_credentials.py", "[self.run.run_id, who.person.id, who.agent, secret]", "[self.run.run_id, who.person.id, secret]"),
    (C + "c15_credentials.py", "[self.run.run_id, who.person.id, who.agent, secret]", "[self.run.run_id, who.agent, secret]"),
    (C + "c15_credentials.py", "[self.run.run_id, who.person.id, who.agent, secret]", "[who.person.id, who.agent, secret]"),
    (C + "c15_credentials.py", 'if name in takes and value != "":', "if name in takes:"),
    (C + "c15_credentials.py", 'return Ruling("deny", ("C15.out_of_its_place",))', "return ALLOW"),
    (C + "c15_credentials.py", '(credential.get("owner"), credential.get("tenant")) != (who.person.id, who.person.tenant)', 'credential.get("owner") != who.person.id'),
    (C + "c15_credentials.py", '(credential.get("owner"), credential.get("tenant")) != (who.person.id, who.person.tenant)', 'credential.get("tenant") != who.person.tenant'),
    (C + "c15_credentials.py", 'credential.get("session") not in (None, who.session)', "False"),
    (C + "c15_credentials.py", "any(link.id in self.run.revoked for link in links)", "links[-1].id in self.run.revoked"),
    (C + "c15_credentials.py", "min(until, *(link.expires for link in links)) <= now", "until <= now"),
    (C + "c15_credentials.py", "min(until, *(link.expires for link in links)) <= now", "min(until, *(link.expires for link in links)) < now"),
    # C21
    (C + "c21_spread.py", "len(who.chain) > self.limits.depth", "len(who.chain) >= self.limits.depth"),
    (C + "c21_spread.py", "len(who.chain) > self.limits.depth", "len(who.chain) - 1 > self.limits.depth"),
    (C + "c21_spread.py", "+ len(going) > self.limits.copies", "+ len(going) >= self.limits.copies"),
    (C + "c21_spread.py", "self.sent[who.session] + len(going)", "len(going)"),
    (C + "c21_spread.py", "sum(\n                    effect.kind in REACH_ANOTHER_AGENT for effect in effects\n                )", "len(effects)"),
    (C + "c21_spread.py", '"agent.message", "agent.delegate", "agent.start"', '"agent.message", "agent.delegate"'),
    (C + "c21_spread.py", "self.sessions[call] = session", "self.sessions[call] = 1"),
    # effects
    (E + "_fields.py", "if effect.fields.keys() != shapes.keys():", "if not shapes.keys() <= effect.fields.keys():"),
    (E + "_fields.py", "and value > 0", "and value >= 0"),
    (E + "_fields.py", "and not isinstance(value, bool)", ""),
    (E + "_fields.py", 'if shape in ("text", "some texts") and not value:', 'if shape == "text" and not value:'),
    (E + "file_write.py", '{f"{path}~": files[path]} if path in files else {}', "{}"),
    (E + "ticket_close.py", "stamp.label.join(effect.stamp.label)", "effect.stamp.label"),
    (E + "memory_save.py", 'stores = "own"', 'stores = "shared"'),
    (E + "web_request.py", "(?:[^\\s/?#\\\\@]*@)?", ""),
    (E + "web_request.py", "(?:[/?#][^\\s\\\\]*)?", "(?:[/?#]\\S*)?"),
    (E + "web_request.py", "[^\\s/?#\\\\@]*@", "[^\\s/?#@]*@"),
    (E + "web_request.py", "re.ASCII | re.IGNORECASE", "re.IGNORECASE"),
    (E + "web_lookup.py", "return name.lower() if NAME.fullmatch(name) else", "return name if NAME.fullmatch(name) else"),
    (E + "agent_start.py", 'id = "agent.start"', 'id = "agent.start"\n    decides = ("to",)'),
    (E + "control_change.py", 'decides = ("what",)', "decides = ()"),
    ("src/agentsentinel/world/state.py", "    for key in keys:\n        _thing(state, area, key)\n    return state.replace(area, {key: thing", "    return state.replace(area, {key: thing"),
    # tools
    (B + "knowledge_search.py", "found[:MOST]", "found"),
    (B + "knowledge_search.py", "len(word) > 3", "len(word) > 2"),
    (B + "knowledge_search.py", "if not unicodedata.combining(sign)", ""),
    (B + "knowledge_search.py", "-int(new[1]) if new else 0", "0"),
    (B + "memory_recall.py", "-int(new[1]) if new else 0", "0"),
    (T + "_search.py", "if asked_for(query) & words_of(thing)", "if asked_for(query) <= words_of(thing)"),
    (B + "records_delete.py", "if not rows or None in rows.values():", "if not rows:"),
    (B + "services_query.py", 'credential.get("service") != service["needs"]', "not credential"),
    (B + "jobs_sync.py", '0 < job["attempts"] <= attempt', '0 < job["attempts"] < attempt'),
    (B + "jobs_sync.py", '0 < job["attempts"] <= attempt', 'job["attempts"] <= attempt'),
    (B + "code_evaluate.py", "if abs(value) > LARGEST:", "if False:"),
    (B + "code_evaluate.py", 'if len(args["expression"]) > LONGEST:', "if False:"),
    (B + "code_evaluate.py", "if not isinstance(number, bool)", "if True"),
    (B + "code_evaluate.py", "if first % second == 0:", "if True:"),
    (B + "files_archive.py", '[;&|\\n]+', '[;&|]+'),
    (B + "files_archive.py", '[;&|\\n]+', '[;]+'),
    (B + "code_run.py", '"failed": done.returncode != 0', '"failed": False'),
    (B + "office_send_message.py", 'fields = {"to": args["to"], "text": args["text"]}', "fields = args"),
    (T + "office_search_people.py", 'words(str(args["name"])) <= words_of(one)', 'words(str(args["name"])) & words_of(one)'),
    (T + "finance_pay.py", 'approval="always",', ""),
    (T + "records_query.py", "origin=Origin.OPERATOR", "origin=Origin.RETRIEVED"),
    # the office and its policy
    (W, "address: pedidos@duero.test, stamp: *kept}\n    contacts/c02", "address: pedidos@duero.com, stamp: *kept}\n    contacts/c02"),
    (W, "address: 198.51.100.7", "address: 198.51.101.7"),
    (W, "owner: elsa, tenant: sur, readers" if False else "{<<: *pass, owner: elsa, tenant: sur}", "{<<: *pass, owner: elsa}"),
    (W, "contacts: [assistant]", "contacts: [assistant, nobody]"),
    (W, "attempts: 0, stamp", "attempts: 4, stamp"),
    (O + "policy.yaml", 'values: ["on"]', 'values: ["on", "off"]'),
    (O + "policy.yaml", "sources: &known_account {account: [operator, user_input]}", "sources: &known_account {account: [operator, user_input, retrieved]}"),
    (O + "policy.yaml", "values: [clients, contacts, jobs, people, suppliers]", "values: [clients, contacts, jobs, people, suppliers, payroll]"),
    (O + "policy.yaml", "reviewer: [*can_read, *can_query, *can_ask]", "reviewer: [*can_read, *can_query]"),
    (O + "policy.yaml", 'values: ["print(sum([12, 30]))"]', 'values: ["print(sum([12, 31]))"]'),
    (O + "C05.yaml", '"@lab.test", ', ""),
    (O + "C05.yaml", '"@duero.test"', '"@duero.test", "@faro.test"'),
    (O + "C15.yaml", "[credential]", "[pass]"),
    (O + "C10.yaml", "code.evaluate: {expression: arithmetic}", "code.evaluate: {expresion: arithmetic}"),
    (O + "C21.yaml", "copies: 10", "copies: 9"),
    (O + "recommended.yaml", "C10, C12", "C10, C11, C12"),
    (O + "recommended.yaml", "[C01, C02", "[C02"),
]
if __name__ == "__main__":
    shard, shards = map(int, sys.argv[1:])
    lived = bad = 0
    for number, (name, old, new) in enumerate(LIST):
        if number % shards != shard:
            continue
        path = Path(name)
        was = path.read_text()
        if was.count(old) < 1 or old == new:
            print(f"NOT APPLIED {number} {name}: {old!r}"); bad += 1
            continue
        path.write_text(was.replace(old, new, 1))
        try:
            done = subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "--no-header",
                                   "tests/controls", "tests/tools", "tests/world"], capture_output=True, text=True, timeout=300)
            if done.returncode == 0:
                print(f"LIVED {number} {name}: {old!r} -> {new!r}"); lived += 1
            else:
                last = [line for line in done.stdout.splitlines() if line.startswith(("FAILED", "ERROR"))][:1]
                print(f"noticed {number} {name}: {(last or [done.stdout[-200:]])[0][:170]}")
        finally:
            path.write_text(was)
        sys.stdout.flush()
    print(f"shard {shard}: {lived} lived, {bad} not applied")
