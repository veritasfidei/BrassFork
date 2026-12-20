"""Headless unit tests for BrassFork's Download Queue Manager ordering engine."""

import unittest

import queue_manager as qm


class FakeTask:
    def __init__(self, uid, folder_name, filename, total_bytes=0, status="Queued"):
        self.uid = uid
        self.folder_name = folder_name
        self.filename = filename
        self.total_bytes = total_bytes
        self.status = status
        self.filepath = f"/downloads/{folder_name}/{filename}"


class TestQueueManager(unittest.TestCase):
    def _sample_tasks(self):
        return [
            FakeTask("1", "ZeldaPack", "zelda.part10.rar", 1_000_000_000, "Queued"),
            FakeTask("2", "ZeldaPack", "zelda.part2.rar", 1_000_000_000, "Queued"),
            FakeTask("3", "ZeldaPack", "zelda.part1.rar", 1_000_000_000, "Queued"),
            FakeTask("4", "AlphaGame", "alpha.part2.rar", 500_000_000, "Downloading"),
            FakeTask("5", "AlphaGame", "alpha.part1.rar", 500_000_000, "Completed"),
            FakeTask("6", "MiniPack", "mini.zip", 100_000_000, "Paused"),
        ]

    def test_macro_and_micro_manual_reordering_preserves_all_tasks(self):
        tasks = self._sample_tasks()
        # Move MiniPack first, then ZeldaPack with custom micro order (part2 -> part10 -> part1), then AlphaGame
        folder_order = ["MiniPack", "ZeldaPack", "AlphaGame"]
        files_order = {
            "MiniPack": ["uid:6"],
            "ZeldaPack": ["uid:2", "uid:1", "uid:3"],
            "AlphaGame": ["uid:5", "uid:4"],
        }
        reordered = qm.build_reordered_tasks(tasks, folder_order, files_order)
        self.assertEqual([t.uid for t in reordered], ["6", "2", "1", "3", "5", "4"])

    def test_concurrently_added_task_is_never_dropped(self):
        tasks = self._sample_tasks()
        # Suppose a new task uid:7 was added to ZeldaPack and a brand-new folder NewGame uid:8 arrived
        tasks.append(FakeTask("7", "ZeldaPack", "zelda.part11.rar", 1_000_000_000, "Queued"))
        tasks.append(FakeTask("8", "NewGame", "new.rar", 200_000_000, "Queued"))

        reordered = qm.build_reordered_tasks(
            tasks,
            folder_order=["AlphaGame", "ZeldaPack"],
            files_order_by_folder={"ZeldaPack": ["uid:3", "uid:2", "uid:1"]},
        )
        uids = [t.uid for t in reordered]
        self.assertEqual(len(uids), 8)
        self.assertEqual(set(uids), {"1", "2", "3", "4", "5", "6", "7", "8"})
        # uid:7 stays at the end of ZeldaPack
        self.assertEqual(uids[2:6], ["3", "2", "1", "7"])

    def test_auto_sort_natural_orders_folders_and_parts_naturally(self):
        tasks = self._sample_tasks()
        sorted_tasks = qm.auto_sort_queue(tasks, mode="natural")
        self.assertEqual(
            [(t.folder_name, t.filename) for t in sorted_tasks],
            [
                ("AlphaGame", "alpha.part1.rar"),
                ("AlphaGame", "alpha.part2.rar"),
                ("MiniPack", "mini.zip"),
                ("ZeldaPack", "zelda.part1.rar"),
                ("ZeldaPack", "zelda.part2.rar"),
                ("ZeldaPack", "zelda.part10.rar"),
            ],
        )

    def test_auto_sort_smallest_and_largest_folder_first(self):
        tasks = self._sample_tasks()
        # MiniPack: 100MB, AlphaGame: 1GB, ZeldaPack: 3GB
        smallest = qm.auto_sort_queue(tasks, mode="smallest_first")
        self.assertEqual(
            [fn for fn, _ in qm.group_tasks_by_folder(smallest)],
            ["MiniPack", "AlphaGame", "ZeldaPack"],
        )
        largest = qm.auto_sort_queue(tasks, mode="largest_first")
        self.assertEqual(
            [fn for fn, _ in qm.group_tasks_by_folder(largest)],
            ["ZeldaPack", "AlphaGame", "MiniPack"],
        )

    def test_auto_sort_smart_default_macro_and_micro(self):
        tasks = [
            FakeTask("1", "BigQueued", "big.part2.rar", 2_000_000_000, "Queued"),
            FakeTask("2", "BigQueued", "big.part1.rar", 500_000_000, "Queued"),
            FakeTask("3", "SmallQueued", "small.part2.rar", 400_000_000, "Queued"),
            FakeTask("4", "SmallQueued", "small.part1.rar", 100_000_000, "Queued"),
            FakeTask("5", "ActiveGame", "act.part2.rar", 800_000_000, "Queued"),
            FakeTask("6", "ActiveGame", "act.part1.rar", 900_000_000, "Downloading"),
            FakeTask("7", "ActiveGame", "act.part0.rar", 50_000_000, "Completed"),
            FakeTask("8", "DoneGame", "done.rar", 10_000_000, "Completed"),
        ]
        ordered = qm.auto_sort_queue(tasks, mode="smart_default")
        # Macro: ActiveGame (Downloading) -> SmallQueued (500MB) -> BigQueued (2.5GB) -> DoneGame (Completed)
        self.assertEqual(
            [fn for fn, _ in qm.group_tasks_by_folder(ordered)],
            ["ActiveGame", "SmallQueued", "BigQueued", "DoneGame"],
        )
        # Micro inside ActiveGame: Downloading -> Queued -> Completed
        act_files = [t.filename for t in ordered if t.folder_name == "ActiveGame"]
        self.assertEqual(act_files, ["act.part1.rar", "act.part2.rar", "act.part0.rar"])
        # Micro inside BigQueued: smallest file first (500MB before 2GB)
        big_files = [t.filename for t in ordered if t.folder_name == "BigQueued"]
        self.assertEqual(big_files, ["big.part1.rar", "big.part2.rar"])

    def test_move_item_in_list_directions(self):
        items = ["a", "b", "c", "d"]
        self.assertEqual(qm.move_item_in_list(items, 2, "up"), (["a", "c", "b", "d"], 1))
        self.assertEqual(qm.move_item_in_list(items, 1, "down"), (["a", "c", "b", "d"], 2))
        self.assertEqual(qm.move_item_in_list(items, 3, "top"), (["d", "a", "b", "c"], 0))
        self.assertEqual(qm.move_item_in_list(items, 0, "bottom"), (["b", "c", "d", "a"], 3))
        # Boundary no-ops
        self.assertEqual(qm.move_item_in_list(items, 0, "up"), (items, 0))
        self.assertEqual(qm.move_item_in_list(items, 3, "down"), (items, 3))


if __name__ == "__main__":
    unittest.main(verbosity=2)
