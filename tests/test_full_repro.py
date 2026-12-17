"""Tests for full-reproduction items 1–9."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dream_memory.budget import BudgetLimits, within_budget
from dream_memory.cli import main as cli_main
from dream_memory.dreaming import (
    DreamScheduler,
    Governance,
    WriteConflictError,
    append_failure,
    rollback_from_snapshot,
    run_dreaming,
    run_goal_evolve,
    run_prune,
)
from dream_memory.dreaming.governance import content_hash
from dream_memory.dreaming.wiki_upsert import discover_duplicate_pairs, _merge_duplicates, WikiUpsertResult
from dream_memory.paths import MemoryRoot
from dream_memory.session import Session
from dream_memory.vector_index import VectorIndex
from dream_memory.wiki import WikiPage, WikiStore, WikiWriteDenied


class FullReproTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dream-full-"))
        self.root = MemoryRoot(self.tmp)
        self.root.ensure_layout()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # --- 1 D4 ---
    def test_01_d4_goal_evolve_gated_and_apply(self):
        append_failure(
            self.root,
            {
                "id": "lab-shared-page",
                "kind": "overwrite",
                "detail": "agents overwrote shared provisions page; verbatim clauses missing",
            },
        )
        gated = run_goal_evolve(self.root, auto_apply=False)
        self.assertEqual(gated.failures_seen, 1)
        self.assertTrue(gated.proposed)
        self.assertTrue(gated.gated)
        self.assertFalse(gated.applied)
        self.assertTrue(Path(gated.proposal_path).exists())

        applied = run_goal_evolve(self.root, auto_apply=True, rebuild=False)
        self.assertTrue(applied.applied)
        text = (self.root.meta / "wiki_build_instructions.md").read_text(encoding="utf-8")
        self.assertIn("One entity", text)
        self.assertIn("verbatim", text.lower())
        # Must not claim project produced LAB scores
        self.assertNotIn("41/57", text)
        self.assertNotIn("57/57", text)

        # D2 must read instructions: same notes, different wiki organization
        from dream_memory.dreaming.instructions import save_instructions, load_policy
        from dream_memory.dreaming.wiki_upsert import run_wiki_upsert
        from dream_memory.notes import NoteStore
        from dream_memory.wiki import WikiStore

        s = Session.start(self.root, "s_contracts")
        for i, name in enumerate(["alpha-co", "beta-co", "gamma-co"]):
            ev = s.log(actor="tool", type="message", content={"text": f"Contract {name} fee is {100+i} USD"})
            n = s.note_draft(
                title=name,
                claim=f"Contract {name} fee is {100+i} USD",
                sources=[ev.pointer()],
                tags=[f"entity:{name}", "contract"],
                status="verified",
            )
            s.note_commit(n.id)
        s.close()

        save_instructions(
            self.root,
            "# Wiki\n\nMode: shared_summary\n",
            reason="test_shared",
            gate="test",
        )
        self.assertEqual(load_policy(self.root).mode, "shared_summary")
        for pg in list(WikiStore(self.root).list_pages()):
            WikiStore(self.root).page_path(pg.slug).unlink(missing_ok=True)
        w1 = run_wiki_upsert(NoteStore(self.root), WikiStore(self.root))
        self.assertEqual(w1.instruction_mode, "shared_summary")
        shared_slugs = set(w1.slugs)

        save_instructions(
            self.root,
            "# Wiki\n\nMode: per_entity\n\n- One entity one page\n- verbatim required\n",
            reason="test_entity",
            gate="test",
        )
        self.assertEqual(load_policy(self.root).mode, "per_entity")
        for pg in list(WikiStore(self.root).list_pages()):
            WikiStore(self.root).page_path(pg.slug).unlink(missing_ok=True)
        w2 = run_wiki_upsert(NoteStore(self.root), WikiStore(self.root))
        self.assertEqual(w2.instruction_mode, "per_entity")
        # shared_summary groups by topic tag -> fewer pages; per_entity -> one per contract
        self.assertLess(len(shared_slugs), len(set(w2.slugs)))
        self.assertGreaterEqual(len(w2.slugs), 3)
        self.assertTrue("contract" in shared_slugs)


    # --- 2 governance R1-R4 ---
    def test_02_governance_single_writer_cas_no_silent_overwrite(self):
        wiki = WikiStore(self.root)
        page = WikiPage(
            slug="contract-a",
            title="Contract A",
            body="# Contract A\n\nTerms (verbatim)\n\nPAY 100 USD\n",
            owners=["agent:acq-1"],
            write_mode="single_writer",
        )
        wiki.upsert(page)
        gov_owner = Governance(self.root, agent_id="agent:acq-1")
        gov_owner.register_entity("contract:a", "contract-a", "agent:acq-1")
        base = content_hash(wiki.get("contract-a").to_markdown())

        # Non-owner must queue, not overwrite
        gov_other = Governance(self.root, agent_id="agent:acq-2")
        other_page = WikiPage(
            slug="contract-a",
            title="Contract A",
            body="# HACKED\n",
            owners=["agent:acq-1"],
            write_mode="single_writer",
        )
        res = gov_other.apply_page_write(wiki, other_page, base_hash=base)
        self.assertTrue(res.queued)
        self.assertFalse(res.ok)
        self.assertIn("Contract A", wiki.get("contract-a").body)
        self.assertNotIn("HACKED", wiki.get("contract-a").body)

        # CAS conflict: stale base_hash
        gov_owner2 = Governance(self.root, agent_id="agent:acq-1")
        # mutate page first
        p = wiki.get("contract-a")
        p.body += "\nextra\n"
        wiki.upsert(p, writer="agent:acq-1")
        stale = WikiPage(
            slug="contract-a",
            title="Contract A",
            body="# stale write\n",
            owners=["agent:acq-1"],
            write_mode="single_writer",
        )
        res2 = gov_owner2.apply_page_write(wiki, stale, base_hash=base)
        self.assertTrue(res2.conflict)
        self.assertNotIn("stale write", wiki.get("contract-a").body)

        # Verbatim check
        ok_page = wiki.get("contract-a")
        ok_page.body = "# Contract A\n\nTerms (verbatim)\n\nPAY 100 USD\n"
        res3 = gov_owner.apply_page_write(
            wiki,
            ok_page,
            base_hash=content_hash(wiki.get("contract-a").to_markdown()),
            verbatim_spans=["PAY 100 USD"],
        )
        self.assertTrue(res3.ok)

        # owners/write_mode enforced on WikiStore.upsert itself
        with self.assertRaises(WikiWriteDenied):
            wiki.upsert(
                WikiPage(slug="contract-a", title="X", body="# stolen\n", owners=["agent:acq-1"]),
                writer="agent:intruder",
            )
        with self.assertRaises(WikiWriteDenied):
            wiki.upsert(
                WikiPage(slug="contract-a", title="X", body="# stolen again\n", owners=["agent:acq-1"]),
            )

    # --- 3 domain-agnostic correction ---
    def test_03_correct_library_main_street(self):
        s = Session.start(self.root, "s_lib")
        ev = s.log(
            actor="tool",
            type="message",
            content={"text": "The library is on the west side of Main Street."},
        )
        n = s.note_draft(
            title="dir",
            claim="The library is on the east side of Main Street",
            sources=[ev.pointer()],
            tags=["city"],
        )
        s.note_commit(n.id)
        s.close()
        r = run_dreaming(self.root)
        self.assertGreaterEqual(r.correct["corrected"], 1)
        fixed = s.notes.get(n.id)
        self.assertIn("west", fixed.claim.lower())
        self.assertIn("library", fixed.claim.lower())

    # --- 4 duplicate discovery beyond aliases ---
    def test_04_discover_and_merge_obvious_duplicates(self):
        w = WikiStore(self.root)
        w.upsert(
            WikiPage(
                slug="main-street",
                title="Main Street",
                body=(
                    "# Main Street\n\n## Summary\nMain Street downtown corridor shops library.\n\n"
                    "## Claims\n<!-- dream:claims -->\n"
                    "- (verified) shops open → notes:n1\n<!-- /dream:claims -->\n"
                ),
            )
        )
        w.upsert(
            WikiPage(
                slug="main-street-dup",
                title="Main Street",
                body=(
                    "# Main Street\n\n## Summary\nMain Street downtown corridor shops library.\n\n"
                    "KEEP THIS MANUAL BODY TEXT\n\n"
                    "## Claims\n<!-- dream:claims -->\n"
                    "- (verified) library west → notes:n2\n<!-- /dream:claims -->\n"
                ),
            )
        )
        pairs = discover_duplicate_pairs(w)
        self.assertTrue(any(a == "main-street-dup" or c == "main-street-dup" for a, c, *_ in pairs))
        res = WikiUpsertResult()
        _merge_duplicates(w, res)
        self.assertTrue(res.merged_duplicates)
        survivor = w.get("main-street") or w.get("main-street-dup")
        self.assertIsNotNone(survivor)
        self.assertIn("KEEP THIS MANUAL BODY TEXT", survivor.body)
        self.assertTrue(w.get("main-street") is None or w.get("main-street-dup") is None)

        # Similar slugs that are NOT the same entity must not merge
        w.upsert(WikiPage(slug="contract", title="Contract Index", body="# Contract Index\n\nLinks only.\n"))
        w.upsert(WikiPage(slug="contract-a", title="Contract A", body="# Contract A\n\nFee 10.\n"))
        pairs2 = discover_duplicate_pairs(w)
        bad = [x for x in pairs2 if set(x[:2]) == {"contract", "contract-a"}]
        self.assertEqual(bad, [], bad)


    # --- 5 prune ---
    def test_05_wiki_prune_archives_and_audits(self):
        w = WikiStore(self.root)
        w.upsert(
            WikiPage(
                slug="old-page",
                title="Old",
                body="# Old\n\n<!-- dream:stale -->\n\n## Claims\n<!-- dream:claims -->\n"
                "- (deprecated) gone → notes:x\n- (verified) keep → notes:y\n"
                "<!-- /dream:claims -->\n",
            )
        )
        # First prune claims on a non-stale page
        w.upsert(
            WikiPage(
                slug="live-page",
                title="Live",
                body="# Live\n\n## Claims\n<!-- dream:claims -->\n"
                "- (deprecated) drop me → notes:a\n- (verified) stay → notes:b\n"
                "<!-- /dream:claims -->\n",
                sources=["transcript:s#1"],
            )
        )
        res = run_prune(self.root)
        self.assertIn("old-page", res.archived_pages)
        self.assertIsNone(w.get("old-page"))
        self.assertTrue(list((self.root.wiki / "_archive").glob("*old-page*.md")))
        live = w.get("live-page")
        self.assertIsNotNone(live)
        self.assertNotIn("drop me", live.body)
        self.assertIn("stay", live.body)
        self.assertTrue(Path(res.audit_path).exists())

    # --- 6 rollback ---
    def test_06_rollback_from_snapshot(self):
        s = Session.start(self.root, "s1")
        n = s.note_draft(title="t", claim="before dream", sources=[], tags=["g"])
        s.note_commit(n.id)
        s.close()
        report = run_dreaming(self.root)
        snap_id = Path(report.snapshot_dir).name
        # Corrupt MEMORY and a wiki page
        self.root.memory_md.write_text("# CORRUPTED\n", encoding="utf-8")
        w = WikiStore(self.root)
        if w.list_pages():
            p = w.list_pages()[0]
            p.body = "# CORRUPTED PAGE\n"
            w.upsert(p, writer="dream:wiki_upsert")
        res = rollback_from_snapshot(self.root, snap_id)
        self.assertTrue(res.ok)
        mem = self.root.memory_md.read_text(encoding="utf-8")
        self.assertNotEqual(mem.strip(), "# CORRUPTED")
        self.assertIn("Standing Rules", mem)

    # --- 7 scheduler single-flight ---
    def test_07_scheduler_idle_scheduled_event_single_flight(self):
        sched = DreamScheduler(self.root, idle_seconds=0.01)
        # idle: with recent activity should skip
        sched.touch_activity()
        skip = sched.trigger_idle()
        self.assertTrue(skip.skipped)

        time.sleep(0.02)
        ok = sched.trigger_idle()
        self.assertTrue(ok.triggered)

        # single-flight: hold lock and ensure second skips
        token = sched._acquire_global()
        busy = sched.trigger_scheduled()
        self.assertTrue(busy.skipped)
        sched._release_global(token)

        ev = sched.trigger_event("notes_committed")
        self.assertTrue(ev.triggered)

    # --- 8 CLI + budgets.json ---
    def test_08_cli_and_budgets_json(self):
        # Custom budget
        self.root.budgets_json.write_text(
            json.dumps({"injected": {"max_lines": 50, "max_bytes": 4000}}) + "\n",
            encoding="utf-8",
        )
        limits = BudgetLimits.from_root(self.root)
        self.assertEqual(limits.max_lines, 50)
        self.assertEqual(limits.max_bytes, 4000)

        s = Session.start(self.root, "s1")
        ev = s.log(actor="agent", type="message", content={"text": "hi"})
        n = s.note_draft(
            title="r",
            claim="verified rule one",
            status="verified",
            sources=[ev.pointer()],
        )
        s.note_commit(n.id)
        s.close()

        code = cli_main(["dream", "--root", str(self.tmp), "--no-d4"])
        self.assertEqual(code, 0)
        report = run_dreaming(self.root, run_d4=False)
        self.assertEqual(report.budget_limits["max_lines"], 50)
        mem = self.root.memory_md.read_text(encoding="utf-8")
        self.assertTrue(within_budget(mem, limits))

    # --- 9 vector index ---
    def test_09_vector_index_tfidf(self):
        w = WikiStore(self.root)
        w.upsert(WikiPage(slug="alpha", title="Alpha", body="alpha bravo library street"))
        w.upsert(WikiPage(slug="beta", title="Beta", body="completely different topic contracts"))
        idx = VectorIndex(root=self.root)
        n = idx.rebuild_from_memory_root(self.root)
        self.assertGreaterEqual(n, 2)
        hits = idx.search("library street", k=2)
        self.assertTrue(hits)
        self.assertEqual(hits[0].doc_id, "wiki:alpha")
        self.assertTrue(idx.path.exists())


    def test_10_multiprocess_no_silent_loss(self):
        import multiprocessing as mp
        from dream_memory.dreaming.governance import Governance, content_hash
        from dream_memory.wiki import WikiPage, WikiStore

        wiki = WikiStore(self.root)
        wiki.upsert(
            WikiPage(slug="shared", title="Shared", body="# Shared\\n\\n", owners=["agent:writer"], write_mode="single_writer"),
            writer="agent:writer",
        )
        Governance(self.root, agent_id="agent:writer").register_entity("e:shared", "shared", "agent:writer")

        def worker(i, root_path, results_path):
            from dream_memory.paths import MemoryRoot
            from dream_memory.wiki import WikiStore, WikiPage
            from dream_memory.dreaming.governance import Governance, content_hash
            import time
            mr = MemoryRoot(root_path)
            wiki = WikiStore(mr)
            gov = Governance(mr, agent_id="agent:writer")
            ok = conflict = 0
            for r in range(8):
                line = f"LINE_p{i}_r{r}"
                for attempt in range(40):
                    page = wiki.get("shared")
                    base = content_hash(page.to_markdown())
                    page.body = page.body.rstrip() + "\\n" + line + "\\n"
                    res = gov.apply_page_write(wiki, page, base_hash=base)
                    if res.ok:
                        ok += 1
                        break
                    conflict += 1
                    time.sleep(0.01)
                else:
                    conflict += 1
            Path(results_path).write_text(f"{ok},{conflict}")

        procs = []
        paths = []
        for i in range(6):
            rp = self.tmp / f"res_{i}.txt"
            paths.append(rp)
            pr = mp.Process(target=worker, args=(i, str(self.tmp), str(rp)))
            procs.append(pr)
            pr.start()
        for pr in procs:
            pr.join(timeout=60)
            self.assertFalse(pr.is_alive())

        body = WikiStore(self.root).get("shared").body
        missing = []
        for i in range(6):
            for r in range(8):
                line = f"LINE_p{i}_r{r}"
                if line not in body:
                    missing.append(line)
        proposals = list((self.root.dream_queue / "proposals").glob("prop_*.json")) if (self.root.dream_queue / "proposals").exists() else []
        coord = self.root.dream_audits / "coord.jsonl"
        conflict_events = 0
        if coord.exists():
            conflict_events = sum(1 for ln in coord.read_text().splitlines() if "cas_conflict" in ln or "lock busy" in ln.lower() or "patch_proposal" in ln)
        if missing:
            self.assertTrue(
                proposals or conflict_events,
                f"lost {len(missing)} lines without conflict/proposal records: {missing[:5]}",
            )
            # Prefer zero loss; if any loss, every loss must be explained by visible conflict records
            # With retries, loss should be 0
        self.assertEqual(missing, [], f"lost lines={len(missing)} proposals={len(proposals)} conflicts={conflict_events}")

    def test_11_d4_paraphrase_and_person_goal(self):
        from dream_memory.dreaming.adapters import OfflineRuleJudge
        from dream_memory.dreaming.instructions import parse_instructions, save_instructions
        from dream_memory.dreaming.wiki_upsert import run_wiki_upsert
        from dream_memory.notes import NoteStore
        from dream_memory.wiki import WikiStore

        j = OfflineRuleJudge()
        para = j.reflect_failure(
            {"detail": "The brief left out payment dates and fee amounts because several writers edited one combined table and later edits replaced earlier ones."},
            "# Wiki\\n\\nMode: shared_summary\\n",
        )
        self.assertEqual(parse_instructions(para).mode, "per_entity")
        self.assertIn("verbatim", para.lower())

        person = j.reflect_failure(
            {"detail": "Organize memory around each person, one page per person, not by contract."},
            "# Wiki\\n\\nMode: shared_summary\\n",
        )
        self.assertEqual(parse_instructions(person).mode, "per_person")
        self.assertNotIn("Terms (verbatim)", person)  # should not inject contract-clause lesson from lone 'contract'

        timeline = j.reflect_failure(
            {"detail": "Please organize facts along a timeline by date."},
            "# Wiki\\n\\nMode: shared_summary\\n",
        )
        self.assertEqual(parse_instructions(timeline).mode, "by_timeline")

        # Non-contract goal changes wiki organization via D2
        s = Session.start(self.root, "s_people")
        for name in ["ada", "bob", "cory"]:
            ev = s.log(actor="tool", type="message", content={"text": f"{name} prefers tea"})
            n = s.note_draft(
                title=name,
                claim=f"{name} prefers tea",
                sources=[ev.pointer()],
                tags=["prefs", f"person:{name}"],
                status="verified",
            )
            s.note_commit(n.id)
        s.close()
        save_instructions(self.root, "# Wiki\\n\\nMode: shared_summary\\n", reason="t", gate="t")
        for pg in list(WikiStore(self.root).list_pages()):
            WikiStore(self.root).page_path(pg.slug).unlink(missing_ok=True)
        w1 = run_wiki_upsert(NoteStore(self.root), WikiStore(self.root))
        save_instructions(self.root, person, reason="person", gate="t")
        for pg in list(WikiStore(self.root).list_pages()):
            WikiStore(self.root).page_path(pg.slug).unlink(missing_ok=True)
        w2 = run_wiki_upsert(NoteStore(self.root), WikiStore(self.root))
        self.assertEqual(w2.instruction_mode, "per_person")
        self.assertGreater(len(set(w2.slugs)), len(set(w1.slugs)))

    def test_12_scheduler_queue_and_direct_lock(self):
        import threading
        from dream_memory.dreaming import DreamScheduler, run_dreaming

        sched = DreamScheduler(self.root, idle_seconds=0)
        res = sched.trigger_scheduled()
        self.assertTrue(res.triggered)
        self.assertTrue(res.job_id)
        done = list((self.root.dream_queue / "done").glob("job_*.json"))
        self.assertTrue(done, "queue/done should record job status")

        # Hold lock; direct run_dreaming should fail/skip
        token = sched._acquire_global()
        raised = []
        def other():
            try:
                run_dreaming(self.root, acquire_lock=True)
            except Exception as e:
                raised.append(e)
        th = threading.Thread(target=other)
        th.start()
        th.join(timeout=10)
        sched._release_global(token)
        self.assertTrue(raised, "second concurrent run_dreaming must not proceed silently")

    def test_13_rollback_saves_pre_state(self):
        s = Session.start(self.root, "s1")
        n = s.note_draft(title="t", claim="before", sources=[], tags=["g"])
        s.note_commit(n.id)
        s.close()
        report = run_dreaming(self.root)
        snap = Path(report.snapshot_dir).name
        self.root.memory_md.write_text("# CORRUPT\\n", encoding="utf-8")
        res = rollback_from_snapshot(self.root, snap)
        self.assertTrue(res.ok)
        self.assertTrue(res.pre_rollback_snapshot)
        pre = self.root.dream_snapshots / res.pre_rollback_snapshot
        self.assertTrue(pre.exists())
        self.assertTrue((pre / "MEMORY.md").exists())
        audit = Path(res.audit_path).read_text(encoding="utf-8")
        self.assertIn("pre_rollback", audit)

    def test_14_same_source_duplicate_merge(self):
        from dream_memory.dreaming.wiki_upsert import discover_duplicate_pairs, _merge_duplicates, WikiUpsertResult
        w = WikiStore(self.root)
        src = ["transcript:ses_x#evt_1"]
        w.upsert(WikiPage(slug="alpha-view", title="Alpha View", body="# Alpha View\\n\\nKEEP_A\\n", sources=src))
        w.upsert(WikiPage(slug="alpha-alt", title="Different Title", body="# Different Title\\n\\nKEEP_B\\n", sources=src))
        pairs = discover_duplicate_pairs(w)
        self.assertTrue(any(x[2] == "same_sources" for x in pairs))
        res = WikiUpsertResult()
        _merge_duplicates(w, res)
        self.assertTrue(res.merged_duplicates)
        survivor = w.get("alpha-view") or w.get("alpha-alt")
        self.assertIsNotNone(survivor)
        self.assertIn("KEEP_A", survivor.body)
        self.assertIn("KEEP_B", survivor.body)


if __name__ == "__main__":
    unittest.main()
