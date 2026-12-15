"""Build the website data files (site/data/*.js) from the verified extracts.

Run:  python3 scripts/build_site_data.py <site dir>
Every figure comes from the same pipeline as the Excel workbook
(build_data / blocs) or from the hash-verified extracts in data/.
"""
import json
import os
import re
import sys
from collections import OrderedDict, defaultdict

sys.path.insert(0, os.path.dirname(__file__))
from build_data import build, summarize, poll_blocs  # noqa: E402
from blocs import FINAL, EXIT_FULL, KIND, GOV_SRC, RES_SRC, self_check  # noqa: E402
from config import ELECTIONS  # noqa: E402
from polls import OUTLETS  # noqa: E402
import build_xlsx as X  # noqa: E402  (labels and note translations, shared with the workbook)
import sitecfg as S  # noqa: E402
from localize_assets import local_image_name  # noqa: E402

DATA = os.path.join(os.path.dirname(__file__), "..", "data")
ORDER = ["2022", "2021", "2020", "2019b", "2019a", "2015", "2013", "2009"]


def die(msg):
    raise SystemExit("ERROR: " + msg)


# ------------------------------------------------------------------ MKs
def split_members(text):
    """Split a comma list of titles; titles may themselves contain ', ' inside parentheses."""
    out, buf = [], ""
    for tok in text.split(","):
        buf = tok if not buf else buf + "," + tok
        if buf.count("(") == buf.count(")"):
            if buf:
                out.append(buf.strip() if not buf.startswith(" ") else buf.strip())
            buf = ""
    if buf:
        die("unbalanced title list")
    return [x for x in out if x]


def read_mk():
    knesset, images, cur = {}, {}, None
    for line in open(os.path.join(DATA, "mk_raw.txt"), encoding="utf-8"):
        line = line.rstrip("\n")
        if line.startswith("K|"):
            cur = line.split("|")[1]
            knesset[cur] = OrderedDict()
        elif line.startswith("F|"):
            _, fac, mem = line.split("|", 2)
            fac = re.sub(r"\[[^\]]*\]$", "", fac)
            knesset[cur][fac] = split_members(mem)
        elif line.startswith("I|"):
            _, title, f = line.split("|", 2)
            images[title] = f
    for k, facs in knesset.items():
        n = sum(len(v) for v in facs.values())
        if n != 120:
            die("Knesset %s has %d members" % (k, n))
    return knesset, images


def read_img_meta():
    meta = {}
    for line in open(os.path.join(DATA, "img_meta_raw.txt"), encoding="utf-8"):
        line = line.rstrip("\n")
        _, title, rest = line.split("|", 2)
        f, rest = rest.split("|", 1)
        artist, lic, _repo = rest.rsplit("|", 2)
        meta[(title, f)] = (artist, lic)
        meta.setdefault(("*", f), (artist, lic))
    return meta


# ------------------------------------------------------------------ results tables
def num(s):
    return int(s.replace(",", "")) if s else None


def read_results():
    raw = open(os.path.join(DATA, "results_raw.txt"), encoding="utf-8").read()
    by_title = {}
    for block in raw.split("==")[1:]:
        title, body = block.split("\n", 1)
        by_title[title] = body
    out = {}
    for key, title in S.HE_ELECTION_ARTICLE.items():
        body = by_title[title]
        rows, info, links, above = [], {}, [], True
        for line in body.split("\n"):
            cells = line.split("|")
            if line.startswith("אחוז החסימה"):
                info["threshold"] = line.split(":", 1)[1].strip()
                above = False
                continue
            if len(cells) == 11 and cells[0] not in ("כינוי הרשימה", "כינוי"):
                name = re.sub(r"\{.*\}", "", cells[0]).strip()
                m = re.search(r"\{(.*)\}", cells[0])
                rows.append(dict(name=name, article=(m.group(1).split(";")[0] if m else ""),
                                 letters=cells[2], leader=cells[3], seats=int(cells[4]),
                                 votes=num(cells[7]), pct=cells[8], passed=above))
            elif cells[0] == 'סה"כ':
                info["seats_total"], info["valid"] = int(cells[1]), num(cells[2])
            elif cells[0] == "בעלי זכות הצבעה":
                info["eligible"] = num(cells[1])
                info["valid_share"] = cells[3]
            elif line.startswith("רשימות המועמדים") or line.startswith("תוצאות הבחירות") \
                    or line.startswith("הודעה בדבר") or line.startswith("פרטי חישוב"):
                m = re.search(r"<([^>]*)>", line)
                label = re.sub(r"\{.*?\}|<.*?>", "", line).strip()
                label = re.sub(r"\s*\(אורכב [^)]*\)", "", label)
                urls = m.group(1).split(";") if m else []
                if urls:
                    links.append(dict(label=label, url=urls[-1] if urls else "",
                                      orig=urls[0]))
        if sum(r["seats"] for r in rows) != 120 or info["seats_total"] != 120:
            die("seat total in results " + key)
        if sum(r["votes"] for r in rows) != info["valid"]:
            die("votes do not add up in results %s: %d vs %d" % (
                key, sum(r["votes"] for r in rows), info["valid"]))
        out[key] = dict(rows=rows, info=info, links=links)
    return out


# ------------------------------------------------------------------ positions
def read_positions():
    pos = {}
    for line in open(os.path.join(DATA, "en_positions_raw.txt"), encoding="utf-8"):
        line = line.rstrip("\n")
        parts = line.split("|")
        if "ERROR" in line:
            continue
        query, title = parts[1], parts[2]
        p = parts[3][len("pos="):]
        pos[query] = (title, p)
    # read in the browser in a separate call (en infobox of the 2021 party)
    pos["Blue and White (political party)"] = ("Blue and White (political party)", "Centre")
    # 2026: articles read on 14 Oct 2026 (only those not read before are added)
    for line in open(os.path.join(DATA, "en_positions_2026_check.txt"), encoding="utf-8"):
        parts = line.rstrip("\n").split("|")
        if len(parts) > 3 and parts[1] not in pos:
            pos[parts[1]] = (parts[2], re.sub(r"\[[^\]]*\]$", "", parts[3][len("pos="):]))
    return pos


def site_position(slug, pos):
    """The site's own position (sitecfg.SITE_POSITION) replaces a missing Wikipedia one."""
    if slug not in S.SITE_POSITION:
        return pos
    if pos["lo"] is not None:
        die("site position for %s, but Wikipedia now gives one (%r): ask Yonatan" % (slug, pos["en"]))
    he, lo, hi, note = S.SITE_POSITION[slug]
    return dict(en="", he=he, lo=lo, hi=hi, note=note, article="", url="", site=True)


# ------------------------------------------------------------------ 2026 sources
def read_candidates_2026():
    """section -> (letters, [(name, he-wiki title or '')]) from the he-wiki infoboxes."""
    out = {}
    for line in open(os.path.join(DATA, "he26_candidates_raw.txt"), encoding="utf-8"):
        line = line.rstrip("\n")
        if not line or line.startswith("SOURCE|"):
            continue
        sec, letters, _box, cands = line.split("|", 3)
        people = []
        for c in cands.split(";") if cands else []:
            bits = c.split("~")
            if len(bits) > 2:
                die("struck-out candidate at top level in %s" % sec)
            people.append((bits[0], bits[1]))
        out[sec] = (letters, people)
    return out


def read_img_2026():
    images, meta = {}, {}
    for line in open(os.path.join(DATA, "img26_raw.txt"), encoding="utf-8"):
        p = line.rstrip("\n").split("|")
        if p[0] == "I":
            images[p[1]] = p[2]
            meta[(p[1], p[2])] = (p[3], p[4])
    return images, meta


def en_url(title):
    return "https://en.wikipedia.org/wiki/" + title.replace(" ", "_")


def he_url(title):
    return "https://he.wikipedia.org/wiki/" + title.replace(" ", "_")


def thumb(file):
    """Commons redirect to a 330px thumbnail (falls back to the original when smaller)."""
    from urllib.parse import quote
    return "https://commons.wikimedia.org/wiki/Special:FilePath/%s?width=330" % quote(file.replace(" ", "_"))


def commons_page(file):
    from urllib.parse import quote
    return "https://commons.wikimedia.org/wiki/File:" + quote(file.replace(" ", "_"))


def r1(x):
    return None if x is None else round(x, 2)


# ------------------------------------------------------------------ main
def main(site):
    self_check()
    knesset, images = read_mk()
    meta = read_img_meta()
    im26, meta26 = read_img_2026()
    for t, f in im26.items():
        images.setdefault(t, f)
    meta.update(meta26)
    results = read_results()
    positions = read_positions()
    polls = build()
    import poll_refs
    matched = poll_refs.match(polls, {k: c["fmt"] for k, c in ELECTIONS.items()})
    unsourced = [p for p in polls if not p["ref"] and not (p["check"] and p["check"]["url"])]
    if unsourced:
        die("polls without a citation: %d (matched %d of %d)" % (len(unsourced), matched, len(polls)))
    summary = summarize(polls)
    pblocs = poll_blocs(polls)

    people = {}

    def person(title, plain=False):
        if plain:   # a candidate without a Hebrew Wikipedia article
            people.setdefault(title, dict(img="", file="", page="", artist="", license="", wiki=""))
            return title
        if title not in people:
            f = images.get(title)
            if f is None:
                # leaders not in the MK extract: look them up in the wider metadata
                cands = [k for k in meta if k[0] == title]
                f = cands[0][1] if cands else ""
            m = meta.get((title, f)) or meta.get(("*", f)) if f else None
            if f and not m:
                die("no credit for image of %s" % title)
            img = thumb(f) if f else ""
            if f:   # after tools/scripts/localize_assets.py the portrait is a local file
                local = os.path.join("assets", "img", "people", local_image_name(f))
                if os.path.exists(os.path.join(site, local)):
                    img = local.replace(os.sep, "/")
            people[title] = dict(img=img, file=f, page=commons_page(f) if f else "",
                                 artist=m[0] if m else "", license=m[1] if m else "",
                                 wiki=he_url(title))
        return title

    elections = []
    all_polls = []
    used_members = defaultdict(set)
    for key in ORDER:
        cfg = ELECTIONS[key]
        kn = S.KNESSET[key]
        res = results[key]
        facs = knesset[kn]
        rows_by_letters = {r["letters"]: r for r in res["rows"]}
        lists = []
        claimed = set()
        for name, seats, bloc, bnote in FINAL[key]:
            if name not in S.LISTS[key]:
                die("no site config for %s %s" % (key, name))
            slug, letters, rec, rnote, rules = S.LISTS[key][name]
            row = rows_by_letters.get(letters)
            if not row:
                die("letters %s not in results %s" % (letters, key))
            if row["seats"] != seats:
                die("seat mismatch %s %s: %d vs %d" % (key, name, row["seats"], seats))
            he_art, en_art = S.PARTY[slug]
            en_art = S.EN_OVERRIDE.get((key, slug), en_art)
            # members
            members = []
            for fac in rules:
                if fac not in facs:
                    die("faction %r missing in Knesset %s" % (fac, kn))
                claimed.add(fac)
                for mname in facs[fac]:
                    mv = S.MEMBER_MOVES.get((key, mname))
                    if mv and mv[1] != name:
                        continue
                    members.append(mname)
            for (k2, mname), (frm, to) in S.MEMBER_MOVES.items():
                if k2 == key and to == name and mname not in members:
                    members.append(mname)
            leader = S.LEADER_TITLE.get(row["leader"], row["leader"])
            if seats:
                if leader not in members:
                    die("leader %s not among members of %s %s" % (leader, key, name))
                members.remove(leader)
                members.insert(0, leader)
            if len(members) != seats:
                die("member count %s %s: %d vs %d seats" % (key, name, len(members), seats))
            for mname in members:
                if mname in used_members[key]:
                    die("member twice: %s %s" % (key, mname))
                used_members[key].add(mname)
                person(mname)
            person(leader)
            # position
            if en_art:
                ptitle, ptext = positions[en_art]
                exp = S.POSITION[en_art]
                if exp[0] != ptext:
                    die("position text changed for %s: %r vs %r" % (en_art, ptext, exp[0]))
                pos = dict(en=ptext, he=exp[1], lo=exp[2], hi=exp[3], note=exp[4],
                           article=ptitle, url=en_url(ptitle))
            else:
                pos = dict(en="", he=S.NO_EN[1], lo=None, hi=None, note="", article="", url="")
            if S.EN_NOTE.get(slug):
                pos["note"] = (pos["note"] + " " if pos["note"] else "") + S.EN_NOTE[slug]
            pos = site_position(slug, pos)
            # polls and exit polls
            tracked = name in [p["name"] for p in cfg["parties"]]
            pavg = None
            if tracked:
                d = summary[key][name]
                pavg = dict(overall=r1(d["overall"]),
                            outlets={o: dict(mean=r1(v), n=n) for o, (v, n) in d["by_outlet"].items()})
            exits = {e["channel"]: e["seats"][name] for e in EXIT_FULL[key]}
            lists.append(OrderedDict(
                id=slug, name=name, ballot=row["name"], letters=letters, leader=leader,
                seats=seats, votes=row["votes"], pct=row["pct"], passed=row["passed"],
                bloc=bloc, blocNote=bnote,
                rec=rec, recNote=rnote,
                members=members,
                memberNotes={m: S.MOVE_NOTE[(key, m)] for m in members if (key, m) in S.MOVE_NOTE},
                heWiki=he_url(he_art), position=pos,
                polls=pavg, exits=exits,
                exitAvg=r1(sum(exits.values()) / len(exits)),
            ))
        unclaimed = [f for f in facs if f not in claimed]
        if unclaimed:
            die("unclaimed factions in %s: %r" % (key, unclaimed))
        if sum(len(l["members"]) for l in lists) != 120:
            die("members total %s" % key)
        # small lists (below threshold and not in FINAL)
        final_letters = {S.LISTS[key][n][1] for n, *_ in FINAL[key]}
        small = [dict(name=r["name"], letters=r["letters"], leader=r["leader"], votes=r["votes"],
                      pct=r["pct"]) for r in res["rows"] if r["letters"] not in final_letters]
        # bloc summaries (same rule as the workbook)
        order = ["C", "O", "N", "X"] if KIND[key] == "rec" else ["C", "O", "X"]
        items = [x for x in pblocs if x["poll"]["election"] == key and x["total"] == 120]
        blocs_polls = {}
        per_outlet = {}
        for o in OUTLETS:
            its = [x for x in items if x["poll"]["outlet"] == o]
            if its:
                per_outlet[o] = {b: sum(x["sums"][b] for x in its) / len(its) for b in order}
                per_outlet[o]["n"] = len(its)
        for b in order:
            vals = [v[b] for v in per_outlet.values()]
            blocs_polls[b] = r1(sum(vals) / len(vals))
        blocs_exit = {}
        bloc_of = {n: b for n, _, b, _ in FINAL[key]}
        for b in order:
            vals = [sum(s for p, s in e["seats"].items() if bloc_of[p] == b) for e in EXIT_FULL[key]]
            blocs_exit[b] = r1(sum(vals) / len(vals))
        blocs_final = {b: sum(s for n, s, bb, _ in FINAL[key] if bb == b) for b in order}
        gov = S.GOVERNMENT[key]
        elections.append(OrderedDict(
            key=key, label=cfg["label"], date=cfg["date"].isoformat(), knesset=kn,
            windowStart=cfg["start"].isoformat(),
            kind=KIND[key], blocOrder=order,
            blocLabels={b: X.labels(key)[b] for b in order},
            government=dict(name=gov[0], date=gov[1], pm=gov[2]) if gov else None,
            info=res["info"], links=res["links"] + S.EXTRA_LINKS.get(key, []),
            heWiki=he_url(S.HE_ELECTION_ARTICLE[key]),
            resultsSrc=RES_SRC[key], govSrc=GOV_SRC[key], recSrc=S.REC_SRC[key],
            recNote=S.REC_NOTE.get(key, ""),
            pollSrc=cfg["source"], tracked=[p["name"] for p in cfg["parties"]],
            notes=X.election_notes(key),
            lists=lists, small=small,
            blocs=dict(polls=blocs_polls, pollsByOutlet={o: {k: r1(v) for k, v in d.items()}
                                                          for o, d in per_outlet.items()},
                       pollsUsed=len(items), exit=blocs_exit, final=blocs_final),
            exitPolls=[dict(channel=e["channel"], actual=e["actual"], version=e["version"],
                            time=e["time"], source=e["source"], note=e["note"], seats=e["seats"])
                       for e in EXIT_FULL[key]],
        ))
        # polls (one row per poll)
        all_polls.extend(poll_rows(key, polls, pblocs, KIND[key]))

    for key, up in S.E2026.items():
        elections.insert(0, election_2026(key, up, polls, summary, pblocs, positions, person))
        all_polls[:0] = poll_rows(key, polls, pblocs, KIND[key])

    # credits for people actually shown
    for t, p in people.items():
        if p["file"] and not p["license"]:
            die("missing license for " + t)
    out = os.path.join(site, "data")
    os.makedirs(out, exist_ok=True)
    checks = OrderedDict()                      # per election: how the poll numbers were checked
    for p in all_polls:
        c = checks.setdefault(p["e"], OrderedDict(n=0, src=0, sec=0, none=0, wiki=0, diffs=0, added=0))
        c["n"] += 1
        k = p["check"]["k"] if p["check"] else "wiki"
        c[k] += 1
        if p["check"] and p["check"]["diffs"]:
            c["diffs"] += 1
        if p["check"] and p["check"]["added"]:
            c["added"] += 1
    meta_out = OrderedDict(
        pollChecks=checks,
        outlets=OrderedDict((o, X.OUTLET_LABEL[o]) for o in OUTLETS),
        predecessors=X.PRED, oldElections=sorted(X.OLD),
        candidates=S.CANDIDATES,
        built=__import__("datetime").date.today().isoformat(),
    )
    write_js(os.path.join(out, "elections.js"), "ELECTIONS", elections)
    write_js(os.path.join(out, "polls.js"), "POLLS", all_polls)
    write_js(os.path.join(out, "people.js"), "PEOPLE", people)
    write_js(os.path.join(out, "meta.js"), "META", meta_out)
    import axes
    axes.self_check()
    e26 = [e for e in elections if e["key"] == "2026"][0]
    write_js(os.path.join(out, "axes.js"), "AXES", axes.load([l["id"] for l in e26["lists"]]))
    print("elections", len(elections), "polls", len(all_polls), "people", len(people),
          "no photo", [t for t, p in people.items() if not p["file"]])


def poll_rows(key, polls, pblocs, kind):
    cfg = ELECTIONS[key]
    order = ["C", "O", "N", "X"] if kind == "rec" else (["C", "O"] if kind == "pre" else ["C", "O", "X"])
    ptotal = {id(x["poll"]): x for x in pblocs}
    out = []
    rows = sorted([p for p in polls if p["election"] == key], key=lambda p: (p["end"], p["outlet"]))
    for p in rows:
        onote = X.OUTLET_NOTE_HE[p["outlet_note"]] if p["outlet_note"] else ""
        if p.get("scenario_note"):
            onote = (onote + "; " if onote else "") + X.SCENARIO_HE[p["scenario_note"]]
        pb = ptotal[id(p)]
        vals, vnotes = {}, {}
        for party in [pp["name"] for pp in cfg["parties"]]:
            v, note = p["values"][party]
            vals[party] = v
            if note:
                vnotes[party] = X.value_note_he(note)
        out.append(OrderedDict(
            e=key, end=p["end"], dateText=p["date_text"], outlet=p["outlet"],
            publisher=p["publisher"], firm=p["firm"] if cfg["fmt"] != "B" else "",
            values=vals, valueNotes=vnotes, outletNote=onote,
            blocs={b: pb["sums"][b] for b in order}, total=pb["total"],
            blocNotes=pb["notes"], src=p["source"], ref=p["ref"], check=check_out(cfg, p["check"])))
    return out


def check_out(cfg, c):
    """What the site shows about the publication check (primary_polls.txt), or None."""
    if not c:
        return None
    from polls import parse_value
    diffs = []
    for cols, old, new in c["diffs"]:
        label = cols
        for party in cfg["parties"]:
            if set(cols.split("+")) & set(party["cols"]):
                label = party["name"]
        diffs.append([label, parse_value(old)[0], parse_value(new)[0]])
    url = c["url"] if re.match(r"https?://", c["url"] or "") else ""
    return OrderedDict(k=c["kind"], url=url, note=c["note"], diffs=diffs, added=c["new"])


def norm_name(s):
    return re.sub(r"[\s\"'׳״\-–]", "", s)


def read_mk26():
    """list name -> [names in list order] from data/mk26_raw.txt (the 120 elected)."""
    out = defaultdict(list)
    for line in open(os.path.join(DATA, "mk26_raw.txt"), encoding="utf-8"):
        line = line.rstrip("\n")
        if not line or line.startswith("#") or line.startswith("SOURCE|"):
            continue
        lst, place, name = line.split("|")
        if int(place) != len(out[lst]) + 1:
            die("mk26_raw: %s place %s out of order" % (lst, place))
        out[lst].append(name)
    if sum(len(v) for v in out.values()) != 120:
        die("mk26_raw: %d elected" % sum(len(v) for v in out.values()))
    return out


def rec_of(name, seats):
    """2026 recommendation to the President for a list (None for a list without seats)."""
    import results_2026 as R
    if not seats:
        return None, ""
    if name not in R.REC:
        die("2026: no recommendation for %s (results_2026.REC)" % name)
    return R.REC[name]


def election_2026(key, up, polls, summary, pblocs, positions, person):
    """2026 after election day: results, the elected, exit polls and the 38th government.

    Same shape as the other elections (upcoming=False). Blocs = coalition and opposition of the
    38th government at its swearing-in, 10 Dec 2026 (KIND "coalition"; user decision, 15 Dec
    2026; before that "pre": the outgoing government against all the other lists). Votes per
    list stay None until the committee's table is read (results_2026.py).
    """
    from blocs import BLOC_COLS, KIND, labels
    import results_2026 as R
    cfg = ELECTIONS[key]
    cands = read_candidates_2026()
    tracked = [p["name"] for p in cfg["parties"]]
    R.self_check(tracked)
    if [x[0] for x in up["lists"]] != tracked:
        die("2026: site lists differ from the tracked poll lists")
    for name in up.get("withdrawn", {}):
        if name not in tracked:
            die("2026: withdrawn list %s is not a tracked list" % name)
    elected = read_mk26()
    bloc_of_col = BLOC_COLS[key]
    exits_all = R.EXIT
    lists, used_sections = [], set()
    for name, slug, sec, en_art, pnote in up["lists"]:
        if sec not in cands:
            die("2026: no he-wiki section %s" % sec)
        used_sections.add(sec)
        letters, people_ = cands[sec]
        if not people_:
            die("2026: no candidates for %s" % sec)
        seats = R.SEATS[name]
        if len(people_) < seats:
            die("2026: %s has %d seats but %d candidates in the extract" % (name, seats, len(people_)))
        # the elected = the first `seats` candidates; check them against the published list
        mk_list = R.MK_LIST.get(sec, name)
        got = elected.get(mk_list, [])
        if len(got) != seats:
            die("2026: %s: %d elected in mk26_raw.txt, %d seats" % (name, len(got), seats))
        for i, (nm, _title) in enumerate(people_[:seats]):
            if norm_name(nm) != norm_name(got[i]) and (mk_list, i + 1) not in R.SPELLING:
                die("2026: %s place %d: candidate %r, elected list %r" % (name, i + 1, nm, got[i]))
        names = [person(t) if t else person(nm, plain=True) for nm, t in people_]
        members = names[:seats]
        party_cols = [pp for pp in cfg["parties"] if pp["name"] == name][0]["cols"]
        blocs_ = {bloc_of_col[c] for c in party_cols}
        if len(blocs_) != 1:
            die("2026: list %s spans blocs" % name)
        ptitle, ptext = positions[en_art]
        exp = S.POSITION[en_art]
        if exp[0] != ptext:
            die("position text changed for %s: %r vs %r" % (en_art, ptext, exp[0]))
        pos = dict(en=ptext, he=exp[1], lo=exp[2], hi=exp[3], note=" ".join(x for x in (exp[4], pnote) if x),
                   article=ptitle, url=en_url(ptitle))
        pos = site_position(slug, pos)
        d = summary[key][name]
        votes = R.VOTES[name] if R.VOTES else None
        exits = {e["channel"]: e["seats"][name] for e in exits_all}
        lists.append(OrderedDict(
            id=slug, name=name, ballot=sec, letters=letters, leader=names[0],
            seats=seats, votes=votes,
            pct=("%.2f%%" % (100.0 * votes / R.TOTALS["valid"])) if votes is not None else None,
            passed=seats > 0,
            bloc=blocs_.pop(), blocNote=R.BLOC_NOTE.get(name, ""),
            rec=rec_of(name, seats)[0], recNote=rec_of(name, seats)[1],
            members=members, memberNotes={}, candidates=names,
            heWiki=he_url(up["he_article"]) + "#" + sec.replace(" ", "_"), position=pos,
            polls=dict(overall=r1(d["overall"]),
                       outlets={o: dict(mean=r1(v), n=n) for o, (v, n) in d["by_outlet"].items()}),
            exits=exits, exitAvg=r1(sum(exits.values()) / len(exits)),
            withdrawn=up.get("withdrawn", {}).get(name),
        ))
    if sum(l["seats"] for l in lists) != 120 or sum(len(l["members"]) for l in lists) != 120:
        die("2026: seats or members do not add up to 120")
    for nm in R.REC:
        if R.SEATS.get(nm, 0) == 0:
            die("2026: recommendation for %s, which has no seats" % nm)
        if R.REC[nm][0] not in S.CANDIDATES:
            die("2026: unknown candidate code %r for %s" % (R.REC[nm][0], nm))
    kind = KIND[key]
    if kind == "coalition":
        # the coalition from the bloc columns must be exactly the government's lists
        got = sorted(l["name"] for l in lists if l["bloc"] == "C")
        if got != sorted(R.GOV_COALITION):
            die("2026: coalition lists %s, government %s" % (got, R.GOV_COALITION))
        for l in lists:
            if (l["seats"] == 0) != (l["bloc"] == "X"):
                die("2026: %s has %d seats and bloc %s" % (l["name"], l["seats"], l["bloc"]))
    lists.sort(key=lambda l: (-l["seats"], -(l["polls"]["overall"] or 0)))
    small = [dict(name=sec, letters=letters, leader=(ppl[0][0] if ppl else ""), votes=None, pct=None)
             for sec, (letters, ppl) in cands.items() if sec not in used_sections and letters]
    order = ["C", "O", "X"] if kind == "coalition" else ["C", "O"]
    items = [x for x in pblocs if x["poll"]["election"] == key and x["total"] == 120]
    per_outlet = {}
    for o in OUTLETS:
        its = [x for x in items if x["poll"]["outlet"] == o]
        if its:
            per_outlet[o] = {b: sum(x["sums"][b] for x in its) / len(its) for b in order}
            per_outlet[o]["n"] = len(its)
    blocs_polls = {b: r1(sum(v[b] for v in per_outlet.values()) / len(per_outlet)) for b in order}
    bloc_of = {l["name"]: l["bloc"] for l in lists}
    blocs_exit = {b: r1(sum(sum(s for p, s in e["seats"].items() if bloc_of[p] == b) for e in exits_all)
                        / len(exits_all)) for b in order}
    blocs_final = {b: sum(l["seats"] for l in lists if l["bloc"] == b) for b in order}
    last = max(p["end"] for p in polls if p["election"] == key)
    t = R.TOTALS
    info = dict(threshold=t["threshold"], seats_total=120, valid=t["valid"], eligible=t["eligible"],
                valid_share=None, voters=t["voters"], invalid=t["invalid"], turnout=t["turnout"])
    return OrderedDict(
        key=key, label=cfg["label"], date=cfg["date"].isoformat(), knesset=up["knesset"],
        windowStart=cfg["start"].isoformat(), upcoming=False, asOf=up["as_of"], lastPoll=last,
        finalAsOf=R.FINAL_AS_OF, votesPending=R.VOTES is None, membersByList=True,
        kind=kind, blocOrder=order, blocLabels={b: labels(key)[b] for b in order},
        government=(dict(name=S.GOVERNMENT[key][0], date=S.GOVERNMENT[key][1], pm=S.GOVERNMENT[key][2])
                    if kind == "coalition" else None),
        outgoing=dict(name=up["outgoing"][0], src=up["outgoing"][1]),
        info=info, links=R.RESULTS_LINKS + (R.GOV_LINKS if kind == "coalition" else []) + up["links"],
        heWiki=he_url(up["he_article"]), enWiki=en_url(up["en_article"]),
        resultsSrc=R.RESULTS_SRC, govSrc=R.GOV_SRC if kind == "coalition" else up["outgoing"][1],
        recSrc=R.REC_SRC, recNote=R.REC_NOTE,
        pollSrc=cfg["source"], tracked=tracked,
        notes=X.election_notes(key) + NOTES_2026 + ([R.GOV_NOTE] if kind == "coalition" else []),
        lists=lists, small=small,
        blocs=dict(polls=blocs_polls, pollsByOutlet={o: {k: r1(v) for k, v in d.items()}
                                                     for o, d in per_outlet.items()},
                   pollsUsed=len(items), exit=blocs_exit, final=blocs_final),
        exitPolls=[dict(channel=e["channel"], actual=e["actual"], version=e["version"],
                        time=e["time"], source=e["source"], note=e["note"], seats=e["seats"],
                        more=R.EXIT_SRC_EXTRA.get(e["channel"], []))
                   for e in exits_all],
    )


NOTES_2026 = [
    "התוצאות: תוצאות האמת הסופיות שפרסמה ועדת הבחירות המרכזית בליל 29–30.10.2026, בכפוף לתיקונים קלים; "
    "הן יוגשו לנשיא ב-4.11.2026.",
    "מספר הקולות לכל רשימה יתווסף כשטבלת הוועדה תיקרא; בינתיים מוצגים המושבים וסכומי הקולות שהוועדה הודיעה עליהם.",
    "הנבחרים: המקומות הראשונים בכל רשימה לפי מספר המושבים, לפני השבעת הכנסת; נבדקו מול רשימת 120 הנבחרים שפורסמה.",
    "גושים: קואליציה ואופוזיציה לפי הרכב הממשלה ה-38 בהשבעתה (10.12.2026). רע\"ם, שתומכת בממשלה מבחוץ, "
    "באופוזיציה; רשימה שהתפצלה אחרי הבחירות – לפי רוב חבריה. עד ההשבעה הוצגו כאן מפלגות הממשלה ה-37 מול כל השאר.",
    "מדגמים: הגרסה המאוחרת ביותר באותו לילה של כאן 11, חדשות 12 וחדשות 13 (החלטתך: בלי ערוץ 14 ו-i24NEWS).",
]


def write_js(path, var, obj):
    with open(path, "w", encoding="utf-8") as f:
        f.write("/* generated by scripts/build_site_data.py - do not edit by hand */\n")
        f.write("window.%s = " % var)
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        f.write(";\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "site")
