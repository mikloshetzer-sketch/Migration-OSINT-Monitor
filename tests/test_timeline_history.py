"""Offline regression tests for historical timeline export."""
import unittest
from unittest.mock import patch
from datetime import datetime
import importlib.util
import ast
from pathlib import Path
from collections import Counter

from analysis.historical_dashboard_cleanup import clean

ROOT = Path(__file__).resolve().parents[1]
# Exercise the exact pure window logic without requiring SQLAlchemy locally.
tree = ast.parse((ROOT / "dashboard/export_dashboard_data.py").read_text())
names = {"_historical_month_windows", "get_signal_timeline", "timeline_timestamp_value"}
module = ast.Module(body=[node for node in tree.body if isinstance(node, ast.FunctionDef)
                          and node.name in names], type_ignores=[])
from datetime import timedelta
ns = dict(datetime=datetime, timedelta=timedelta, Counter=Counter,
          TIMELINE_WINDOW_HOURS=2160, safe_int=lambda x: int(x or 0),
          format_datetime=lambda x: x.strftime("%Y-%m-%dT%H:%M:%SZ"))
exec(compile(module, "timeline_window_functions", "exec"), ns)


class HistoryLogicTests(unittest.TestCase):
    def test_calendar_boundaries(self):
        start = datetime(2026, 8, 16, 10)
        end = datetime(2026, 10, 5, 12)
        windows = list(ns["_historical_month_windows"](start, end))
        self.assertEqual(windows, [(start, datetime(2026, 9, 1)),
            (datetime(2026, 9, 1), datetime(2026, 10, 1)),
            (datetime(2026, 10, 1), end)])
        self.assertEqual(list(ns["_historical_month_windows"](
            datetime(2026,12,31), datetime(2027,1,2)))[0][1], datetime(2027,1,1))

    def test_recent_and_older_merged_without_global_cap(self):
        now = datetime(2026,12,19,20)
        earliest = datetime(2026,8,16)
        ns["utc_now"] = lambda: now
        ns["_timeline_history_start"] = lambda session, end: earliest
        calls = []
        def read(session, lo, hi, historical):
            calls.append((lo,hi,historical))
            i = len(calls)
            return [{"timeline_id":f"operational:{i}", "timestamp":ns["format_datetime"](lo),
                     "layer":"OPERATIONAL", "source":"X", "type":"TEST"}], False
        ns["_get_signal_timeline_window"] = read
        result = ns["get_signal_timeline"](None)
        self.assertEqual(len(calls), 3)
        self.assertEqual(result["total_items"], 3)
        self.assertEqual(result["operational_count"], 3)
        self.assertEqual(sum(bool(x.get("historical_backfill")) for x in result["items"]),2)
        self.assertEqual(result["history_start"],"2026-08-16T00:00:00Z")
        self.assertEqual(calls[0][0], now-timedelta(days=90))
        self.assertEqual(calls[-1][1],calls[0][0])
        self.assertFalse(result["history_is_complete"])

    def test_suppressed_link_never_returns(self):
        d={"signal_timeline":{"items":[
            {"timeline_id":"correlated:100", "event_group_id":8,"linked_post_id":2,"layer":"CORRELATED"},
            {"timeline_id":"correlated:101", "event_group_id":7,"linked_post_id":3,"layer":"CORRELATED"},
            {"timeline_id":"correlated:102", "event_group_id":9,"linked_post_id":4,"layer":"CORRELATED"}]}}
        out,counts=clean(d,{"post":{2},"influence_signal":set()},{7})
        self.assertEqual(counts["timeline"],2)
        self.assertEqual(out["signal_timeline"]["total_items"],1)
        self.assertNotIn("linked_post_id",out["signal_timeline"]["items"][0])


@unittest.skipUnless(importlib.util.find_spec("sqlalchemy"),"SQLAlchemy required for integration test")
class SQLiteIntegration(unittest.TestCase):
    def test_historical_and_recent_operational_records(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        from database.models import Base, Post
        from dashboard import export_dashboard_data as mod
        engine=create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        now=datetime(2026,12,19,20)
        cutoff=now-timedelta(days=90)
        dates=[datetime(2026,8,16,10),datetime(2026,9,1),cutoff,
               datetime(2026,12,19,10),now+timedelta(days=1)]
        with Session(engine) as session:
            for i,dt in enumerate(dates,1):
                session.add(Post(source="TEST",post_id=str(i),text="synthetic test",
                     published_at=dt,collected_at=dt,signal_type="TEST",
                     extraction_confidence=0.5))
            session.commit()
            with patch.object(mod,"utc_now",return_value=now):
                result=mod.get_signal_timeline(session)
            self.assertEqual(result["total_items"],4)
            self.assertEqual(len({x["timeline_id"] for x in result["items"]}),4)
            self.assertEqual(result["history_start"],"2026-08-16T10:00:00Z")
            self.assertEqual(sum(bool(x.get("historical_backfill")) for x in result["items"]),2)
            self.assertEqual(session.query(Post).count(),5)
        engine.dispose()

if __name__=="__main__":
    unittest.main()
