"""Turns Vader's replies and events into Slack messages."""
import time

SEV_ICON = {"critical": ":red_circle:", "high": ":large_orange_circle:", "medium": ":large_yellow_circle:",
            "low": ":white_circle:", "info": ":information_source:"}
VERDICT_ICON = {"BLOCK": ":no_entry:", "HOLD": ":raised_hand:", "MINOR": ":large_yellow_circle:",
                "PASS": ":white_check_mark:"}
MERGE_ICON = {"merged": ":twisted_rightwards_arrows:", "conflict": ":x:", "skipped": ":double_vertical_bar:",
              "failed": ":warning:"}
LIMIT = 39_000  # Slack takes up to 40,000 characters a message
REPORT_TOP = 8  # most serious findings repeated in the end-of-review report

HELP = """*Vader* runs six validators on a change and gives a verdict. Commands:
`/vader status` · `/vader stop` · `/vader start`
`/vader auto on` · `/vader auto off` (automatic PR reviews)
`/vader models` · `/vader model <name>`
`/vader pr <number or link>` (one GitHub PR, all six validators) · `/vader pr <number> <validator>`
`/vader pr <number> dry` (review only: no merge, no PR comment)
`/vader cancel <number or review id>` · `/vader last` · `/vader last <number>`
`/vader merge <number>` (merge into the branch it targets; asks first if there's anything to know)
`/vader ask <number> <question>` (ask about a PR's code: a part of it, or a problem you suspect)
`/vader review <input>` (all six validators) · `/vader run <validator> <input>`
Validators: security, correctness, qa, architecture, compliance, performance
Input can be a bare diff, or labeled sections (new lines with Shift+Enter):
`TITLE:` · `TICKET:` · `DESCRIPTION:` · `DIFF:`
`/vader commands` lists every command with what it does."""

# (command, what it does), in the order /vader commands lists them
COMMANDS = [
    ("/vader help", "a short summary of the commands"),
    ("/vader commands", "this list"),
    ("/vader status", "on or off, automation, the model, what's being reviewed and what's queued"),
    ("/vader stop", "stop accepting reviews; queued ones wait, and the running one finishes"),
    ("/vader start", "start accepting reviews again"),
    ("/vader auto on", "review new PR commits from GitHub automatically"),
    ("/vader auto off", "stop reviewing PRs automatically"),
    ("/vader models", "the allowed models, the active one, and which validator uses which"),
    ("/vader model <name>", "switch the active model and load it (not while a review runs)"),
    ("/vader pr <number or link>", "review one GitHub PR with all six validators; a PASS merges it"),
    ("/vader pr <number> <validator>", "review it with one validator (never merges)"),
    ("/vader pr <number> dry", "review only: no merge and no PR comment"),
    ("/vader cancel <number or review id>", "drop a queued review, or stop the running one before its next "
                                            "validator"),
    ("/vader last", "the latest verdicts, with links to their reports"),
    ("/vader last <number>", "one PR's latest reviews and their top findings"),
    ("/vader merge <number>", "merge the PR into the branch it targets; asks you to confirm if it wasn't "
                              "reviewed or the review found anything (listed users only)"),
    ("/vader ask <number> <question>", "ask about a PR's code, such as one part of it or a problem you "
                                       "suspect; answered in a thread, with the lines it relies on"),
    ("/vader review <input>", "review a pasted diff with all six validators"),
    ("/vader run <validator> <input>", "review a pasted diff with one validator"),
    ("@Vader <command>", "any command above, answered in a thread"),
]


def commands() -> str:
    return "*Vader commands*\n" + "\n".join(f"`{c}`: {what}" for c, what in COMMANDS)


def unescape(text: str) -> str:
    """Slack sends &, <, and > in message and command text as &amp;, &lt;, and &gt;; pasted code needs them
    back."""
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def esc(text) -> str:
    """Text from a PR or a model, made safe to post: <!channel>, <@user>, and <url|label> show as written
    instead of pinging people or hiding links."""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def cut(text: str) -> str:
    return text if len(text) <= LIMIT else text[:LIMIT] + "\n_(truncated)_"


def review_name(r: dict) -> str:
    """A review as one phrase: its PR (linked) and title, marked if it's a dry run."""
    pr, title = r.get("pr"), f"_{esc(r.get('title') or r.get('id') or 'untitled')}_"
    dry = " (dry run)" if r.get("dry") else " (question)" if r.get("question") else ""
    if not pr:
        return title + dry
    ref = f"{pr['repo']}#{pr['number']}"
    if pr.get("url"):
        ref = f"<{pr['url']}|{ref}>"
    return f"{ref} {title}{dry}"


def status(s: dict) -> str:
    lines = [f"*Vader* is {':large_green_circle: running' if s['enabled'] else ':red_circle: stopped'}"
             f" · automation {'on' if s['automation'] else 'off'} · model `{s['model']}`"]
    server, loaded = s.get("model_server") or {}, s.get("loaded")
    if not server.get("reachable", True):
        lines.append(f":warning: Vader can't reach the model server at {esc(server.get('url', '?'))}")
    elif loaded is None:
        lines.append("Loaded: up to the model server")
    else:
        lines.append("Loaded: " + (", ".join(f"`{m['name']}` ({m['size_gb']} GB)" for m in loaded) or "nothing yet"))
    run = s.get("running")
    if run and run.get("question"):
        lines.append(f":speech_balloon: Answering a question about {review_name(run)} · {minutes(run['elapsed_s'])}")
    elif run:
        lines.append(f":gear: Reviewing {review_name(run)}: {run['done']}/{run['total']} validators "
                     f"done{', now ' + run['current'] if run['current'] else ''} · {minutes(run['elapsed_s'])}"
                     + (f" of ~{minutes(run['estimate_s'])}" if run.get("estimate_s") else ""))
    queued = "".join(f"\n  • {review_name(q)} ({q['source']})" for q in s["queue"])
    lines.append(f"Queue: {len(s['queue'])} waiting{queued}")
    gh = s["github"]
    lines.append("GitHub: " + (", ".join(gh["repos"]) if gh["configured"] else "not configured"))
    lines.append("Auto-merge: " + (f"PASS → `{esc(s['auto_merge'])}`" if s.get("auto_merge") else "off")
                 + " · Closing linked issues: " + ("on" if s.get("close_issues") else "off"))
    return "\n".join(lines)


def issue_closed(e: dict) -> str:
    how = "was merged" if e["merged"] else "was closed without merging"
    return (f":white_check_mark: Closed issue <{e['url']}|{e['repo']}#{e['issue']}> _{esc(e['title'])}_: "
            f"PR #{e['pr']} {how}.")


def merge(status: str, message: str) -> str:
    """What happened when Vader tried to merge a PR that passed (the message can include the PR's branch name)."""
    return f"{MERGE_ICON.get(status, '')} {esc(message)}"


def models(m: dict) -> str:
    lines = [f"Active model: `{m['active']}` (for validators without their own in models.yaml)"]
    if m.get("validators"):
        lines.append("Validators: " + " · ".join(f"{k} `{model}`" for k, model in m["validators"].items()))
    for e in m["models"]:
        flags = []
        if not e["enabled"]:
            flags.append("disabled")
        if e["available"] is False:
            flags.append("not on the model server")
        mark = ":arrow_right:" if e["name"] == m["active"] else "•"
        lines.append(f"{mark} `{e['name']}` _{e['tier']}_" + (f" ({', '.join(flags)})" if flags else "")
                     + (f": {e['note']}" if e["note"] else ""))
    return "\n".join(lines)


def minutes(seconds: float) -> str:
    return f"{seconds:.0f}s" if seconds < 90 else f"{seconds / 60:.1f} min"


def model_list(review: dict) -> str:
    """`a` for one model; `a` (security, qa), `b` (correctness) for several."""
    groups: dict[str, list[str]] = {}
    for key in review["validators"]:
        groups.setdefault(review.get("models", {}).get(key, review["model"]), []).append(key)
    if len(groups) == 1:
        return f"`{next(iter(groups))}`"
    return ", ".join(f"`{m}` ({', '.join(keys)})" for m, keys in groups.items())


def started(review: dict) -> str:
    text = (f":gear: Vader started the review on {model_list(review)} with {len(review['validators'])} validator(s)"
            f" · {len(review['files'])} file(s)")
    if review["parts"] > 1:
        text += f" in {review['parts']} parts (too large to review at once)"
    if review.get("ci") is not None:
        text += "\nCI: " + (", ".join(f"{esc(c['name'])} {c['conclusion'] or c['status']}" for c in review["ci"])
                            or "no checks ran")
    skipped = review["skipped_files"]
    if skipped:
        shown = ", ".join(f"`{esc(s['path'])}` ({s['reason']})" for s in skipped[:8])
        text += f"\nNot reviewed: {shown}" + (f" and {len(skipped) - 8} more" if len(skipped) > 8 else "")
    return text


def estimate(estimate_s: float, limit_s: float | None, calls: int) -> str:
    text = f":stopwatch: Estimated about {minutes(estimate_s)} ({calls} model call(s))"
    if limit_s and estimate_s > limit_s:
        text += (f". That's over the {minutes(limit_s)} limit, so whatever isn't done by then will be skipped "
                 "and the verdict will be HOLD.")
    return text


def validator_result(r: dict) -> str:
    model = f" · `{r['model']}`" if r.get("model") else ""
    if r["status"] == "failed":
        return (f":warning: Review FAILED: {esc(r['error'])}. This counts as missing evidence, not a clean "
                f"review.{model}")
    if not r["findings"]:
        text = f":white_check_mark: No findings{model}"
    else:
        lines = [f"{len(r['findings'])} finding(s) · {r['seconds']}s{model}"]
        for f in r["findings"]:
            loc = f.get("file") or "PR-level"
            if f.get("line"):
                loc += f":{f['line']}"
            lines.append(f"{SEV_ICON[f['severity']]} *{f['severity']}* `{esc(f.get('category', '?'))}` "
                         f"{esc(loc)}\n{esc(f['description'])}")
            if f.get("suggestedFix"):
                lines.append(f"    _fix:_ {esc(f['suggestedFix'])}")
        text = "\n".join(lines)
    for x in r.get("rejected") or []:
        text += (f"\n:wastebasket: _Dropped after checking ({x['severity']}): {esc(x['description'][:150])} "
                 f"Reason: {esc(x['reason'])}_")
    if r.get("omitted"):
        text += f"\n_{r['omitted']} lower-severity finding(s) not shown_"
    if r.get("dropped"):
        text += f"\n:warning: {r['dropped']} malformed finding(s) dropped"
    if r["status"] == "partial":
        text += f"\n:warning: Incomplete ({esc(r['error'])}). This counts as missing evidence."
    if r.get("note"):
        text += f"\n:information_source: {esc(r['note'][0].upper() + r['note'][1:])}"
    return cut(text)


def verdict(review: dict) -> str:
    """The end-of-review report: verdict, one line per validator, and the most serious findings."""
    v = review["verdict"]
    seconds = round((review["finished"] or 0) - (review["started"] or review["finished"] or 0))
    lines = [f"{VERDICT_ICON.get(v, '')} *Verdict: {v}*: {review['verdict_reason']} · {model_list(review)} · "
             f"{minutes(seconds)}"]
    m = review.get("meta") or {}
    if m.get("url"):
        lines[0] += f" · <{m['url']}|{m['repo']}#{m['number']}>"

    lines.append("*Summary*")
    for r in review["results"]:
        if r["status"] == "failed":
            status = f":warning: failed: {esc(r['error'])}"
        elif not r["findings"]:
            status = ":white_check_mark: no findings"
        else:
            worst = r["findings"][0]["severity"]  # findings are sorted most severe first
            status = f"{SEV_ICON[worst]} {len(r['findings'])} finding(s), worst *{worst}*"
        if r["status"] == "partial":
            status += " (incomplete)"
        if r.get("note"):
            status += " (answered without thinking)"
        lines.append(f"{r.get('icon', '')} {r['display_name']}: {status}")

    serious = [(r["display_name"], f) for r in review["results"] for f in r["findings"]
               if f["severity"] in ("critical", "high")]
    if serious:
        lines.append("*Most serious*")
        for name, f in serious[:REPORT_TOP]:
            loc = (f.get("file") or "PR-level") + (f":{f['line']}" if f.get("line") else "")
            desc = f["description"] if len(f["description"]) <= 200 else f["description"][:200] + "…"
            lines.append(f"{SEV_ICON[f['severity']]} *{f['severity']}* · {name} · `{esc(loc)}`: {esc(desc)}")
        if len(serious) > REPORT_TOP:
            lines.append(f"_…and {len(serious) - REPORT_TOP} more in the thread_")
    if review["results"]:
        lines.append("_Each validator's full findings are in this thread._")
    if review.get("dry"):
        lines.append("_Dry run: nothing was merged or posted to GitHub._")
    return cut("\n".join(lines))


def finding_line(f: dict, name: str) -> str:
    loc = (f.get("file") or "PR-level") + (f":{f['line']}" if f.get("line") else "")
    desc = f["description"] if len(f["description"]) <= 200 else f["description"][:200] + "…"
    return f"{SEV_ICON[f['severity']]} *{f['severity']}* · {name} · `{esc(loc)}`: {esc(desc)}"


def recent(records: list[dict], ref: str = "") -> str:
    """`/vader last`: the latest reviews, or one PR's, newest first."""
    if not records:
        return f"No finished reviews of PR `{esc(ref)}` are on record." if ref else "No finished reviews on record."
    lines = [f"*Latest reviews of {review_name(records[0]) if ref else 'any change'}*"]
    for r in records:
        when = time.strftime("%b %d %H:%M", time.localtime(r["finished"])) if r.get("finished") else "?"
        line = f"{VERDICT_ICON.get(r['verdict'], '')} *{r['verdict']}* · {when}"
        if not ref:
            line += f" · {review_name(r)}"
        elif r.get("dry"):
            line += " (dry run)"
        if r.get("sha"):
            line += f" · `{r['sha'][:7]}`"
        if r.get("comment_url"):
            line += f" · <{r['comment_url']}|report>"
        if (r.get("merge") or {}).get("status") == "merged":
            line += f" · merged into `{esc(r['merge']['branch'])}`"
        lines.append(line)
        if ref:
            lines.append(f"    {esc(r['reason'])}")
            for f in r["findings"][:3]:
                lines.append("    " + finding_line(f, f["validator"]))
            if r["findings_total"] > 3:
                lines.append(f"    _…and {r['findings_total'] - 3} more_")
    return cut("\n".join(lines))


def merge_confirm(r: dict, again: str) -> str:
    """What a person should know before `/vader merge` merges, and how to go ahead."""
    lines = [f":warning: Before merging {review_name(r)} into `{esc(r['base'])}`:"]
    lines += [f"• {esc(w)}" for w in r["warnings"]]
    if r.get("findings"):
        lines.append("*What the review found*")
        lines += [finding_line(f, f["validator"]) for f in r["findings"][:REPORT_TOP]]
    lines.append(f"Are you sure? To merge anyway, run `{again}` within 10 minutes.")
    return cut("\n".join(lines))


def answer(review: dict) -> str:
    """The answer to `/vader ask`, with the code it relies on."""
    a = review.get("answer") or {}
    seconds = round((review["finished"] or 0) - (review["started"] or review["finished"] or 0))
    m = review.get("meta") or {}
    pr = f" · <{m['url']}|{m['repo']}#{m['number']}>" if m.get("url") else ""
    lines = [f":speech_balloon: *Answer* · `{review.get('model')}` · {minutes(seconds)}{pr}",
             f"> {esc(review['question'])}"]
    if a.get("text"):
        lines.append(esc(a["text"]))
    if a.get("error"):
        lines.append(f":warning: {esc(a['error'])}")
    if a.get("references"):
        lines.append("*Code it relies on*")
        for ref in a["references"]:
            loc = (ref.get("file") or "?") + (f":{ref['line']}" if ref.get("line") else "")
            quote = (ref.get("evidence") or "").strip().splitlines()
            lines.append(f"`{esc(loc)}`" + (f": `{esc(quote[0][:150])}`" if quote else ""))
    if a.get("unverified"):
        lines.append(f"_{a['unverified']} quote(s) that weren't in the code were left out._")
    lines.append("_The answer comes from the model: check the code it points to._")
    return cut("\n".join(lines))


def cancelled(e: dict) -> str:
    text = f":no_entry_sign: {esc(e['by'])} cancelled this review"
    return text + (". It stopped before its next validator; nothing was merged or posted." if e.get("was_running")
                   else " before it started.")


def pr_header(review: dict, position: int) -> str:
    m = review["meta"]
    return (f":mag: PR <{m['url']}|{m['repo']}#{m['number']}> _{esc(review['title'])}_ by `{esc(m['author'])}`"
            + (f"\nLinked ticket: #{m['linked_issue']}" if m.get("linked_issue") else "\nNo linked ticket")
            + f"\nQueued for review (position {position})")
