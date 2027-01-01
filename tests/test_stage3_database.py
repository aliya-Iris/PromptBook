from __future__ import annotations

import unittest
from pathlib import Path

from database import Database
from tests.support import make_scratch_dir, remove_scratch_dir


class Stage3DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, self.root)
        self.db_path = self.root / "data" / "prompts.db"
        self.db = Database(self.db_path)
        self.addCleanup(self.db.close)

    def _category_names(self):
        return [row["name"] for row in self.db.list_categories()]

    def _prompt_titles(self, category_id):
        return [row["title"] for row in self.db.list_prompts(category_id)]

    def _category_orders(self):
        return [
            (row["id"], row["is_pinned"], row["sort_order"])
            for row in self.db.list_categories()
        ]

    def _prompt_orders(self, category_id):
        return [
            (row["id"], row["is_pinned"], row["sort_order"])
            for row in self.db.list_prompts(category_id)
        ]

    # ---------- settings ----------

    def test_settings_get_set_overwrite_and_persist_without_schema_change(self) -> None:
        self.assertIsNone(self.db.get_setting("sub_view_mode"))
        self.assertEqual(self.db.get_setting("sub_view_mode", "list"), "list")
        self.db.set_setting("sub_view_mode", "grid")
        self.assertEqual(self.db.get_setting("sub_view_mode"), "grid")
        self.db.set_setting("sub_view_mode", "list")
        self.assertEqual(self.db.get_setting("sub_view_mode"), "list")
        self.db.set_setting("custom_key", "值")
        self.db.close()

        reopened = Database(self.db_path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.get_setting("sub_view_mode"), "list")
        self.assertEqual(reopened.get_setting("custom_key"), "值")
        self.assertEqual(
            {
                row[0]
                for row in reopened.conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name NOT LIKE 'sqlite_%'"
                )
            },
            {"categories", "prompts", "settings"},
        )
        with self.assertRaises(ValueError):
            self.db.set_setting("", "x")
        with self.assertRaises(TypeError):
            self.db.set_setting("k", 1)  # type: ignore[arg-type]

    # ---------- 主目录置顶与重排 ----------

    def test_category_pin_unpin_moves_to_target_partition_end(self) -> None:
        a = self.db.create_category("甲")
        b = self.db.create_category("乙")
        c = self.db.create_category("丙")
        self.assertTrue(self.db.set_category_pinned(b, True))
        self.assertEqual(self._category_names(), ["乙", "甲", "丙"])
        self.assertEqual(
            self._category_orders(), [(b, 1, 0), (a, 0, 1), (c, 0, 2)]
        )

        self.assertTrue(self.db.set_category_pinned(c, True))
        self.assertEqual(self._category_names(), ["乙", "丙", "甲"])
        self.assertEqual(
            self._category_orders(), [(b, 1, 0), (c, 1, 1), (a, 0, 2)]
        )

        self.assertTrue(self.db.set_category_pinned(b, False))
        self.assertEqual(self._category_names(), ["丙", "甲", "乙"])
        self.assertEqual(
            self._category_orders(), [(c, 1, 0), (a, 0, 1), (b, 0, 2)]
        )

        # 已处于目标状态不改变顺序；不存在返回 False。
        self.assertTrue(self.db.set_category_pinned(c, True))
        self.assertEqual(self._category_names(), ["丙", "甲", "乙"])
        self.assertFalse(self.db.set_category_pinned(999_999, True))

        # 新加条目从未置顶末尾继续追加。
        d = self.db.create_category("丁")
        self.assertEqual(self._category_names(), ["丙", "甲", "乙", "丁"])
        self.assertEqual(self.db.get_category(d)["is_pinned"], 0)
        self.assertEqual(self.db.get_category(d)["sort_order"], 3)

    def test_category_reorder_is_strictly_within_one_partition_and_persists(self) -> None:
        a = self.db.create_category("甲")
        b = self.db.create_category("乙")
        c = self.db.create_category("丙")
        d = self.db.create_category("丁")
        self.db.set_category_pinned(b, True)
        self.db.set_category_pinned(d, True)
        self.assertEqual(self._category_names(), ["乙", "丁", "甲", "丙"])

        self.assertTrue(self.db.reorder_categories(True, [d, b]))
        self.assertEqual(self._category_names(), ["丁", "乙", "甲", "丙"])
        self.assertEqual(
            self._category_orders(), [(d, 1, 0), (b, 1, 1), (a, 0, 2), (c, 0, 3)]
        )

        snapshot = self._category_orders()
        with self.assertRaises(ValueError):
            self.db.reorder_categories(True, [d, a])  # 普通区混进置顶区
        with self.assertRaises(ValueError):
            self.db.reorder_categories(True, [d])  # 漏项
        with self.assertRaises(ValueError):
            self.db.reorder_categories(False, [c, c, a])  # 重复
        with self.assertRaises(ValueError):
            self.db.reorder_categories(False, [c, a, b])  # 跨区
        with self.assertRaises(ValueError):
            self.db.reorder_categories(True, "12")  # type: ignore[arg-type]
        self.assertEqual(self._category_orders(), snapshot)

        self.assertTrue(self.db.reorder_categories(False, [c, a]))
        self.assertEqual(self._category_names(), ["丁", "乙", "丙", "甲"])
        self.assertEqual(self._category_orders()[-2:], [(c, 0, 2), (a, 0, 3)])

        self.db.close()
        reopened = Database(self.db_path)
        self.addCleanup(reopened.close)
        self.assertEqual(
            [row["name"] for row in reopened.list_categories()],
            ["丁", "乙", "丙", "甲"],
        )

    # ---------- 次目录置顶与重排 ----------

    def test_prompt_pin_unpin_affects_only_its_category_and_appends_to_partition(self) -> None:
        cat_a = self.db.create_category("甲类")
        cat_b = self.db.create_category("乙类")
        p1 = self.db.create_prompt(cat_a, "一")
        p2 = self.db.create_prompt(cat_a, "二")
        p3 = self.db.create_prompt(cat_a, "三")
        q1 = self.db.create_prompt(cat_b, "别动")
        self.db.set_prompt_pinned(q1, True)
        other_before = self._prompt_orders(cat_b)

        self.assertTrue(self.db.set_prompt_pinned(p2, True))
        self.assertEqual(self._prompt_titles(cat_a), ["二", "一", "三"])
        self.assertEqual(
            self._prompt_orders(cat_a), [(p2, 1, 0), (p1, 0, 1), (p3, 0, 2)]
        )
        self.assertTrue(self.db.set_prompt_pinned(p3, True))
        self.assertEqual(self._prompt_titles(cat_a), ["二", "三", "一"])
        self.assertEqual(
            self._prompt_orders(cat_a), [(p2, 1, 0), (p3, 1, 1), (p1, 0, 2)]
        )
        self.assertEqual(self._prompt_orders(cat_b), other_before)

        self.assertTrue(self.db.set_prompt_pinned(p2, False))
        self.assertEqual(self._prompt_titles(cat_a), ["三", "一", "二"])
        self.assertEqual(
            self._prompt_orders(cat_a), [(p3, 1, 0), (p1, 0, 1), (p2, 0, 2)]
        )
        self.assertTrue(self.db.set_prompt_pinned(p3, True))
        self.assertEqual(self._prompt_titles(cat_a), ["三", "一", "二"])
        self.assertFalse(self.db.set_prompt_pinned(999_999, True))

        p4 = self.db.create_prompt(cat_a, "四")
        self.assertEqual(self._prompt_titles(cat_a), ["三", "一", "二", "四"])
        self.assertEqual(self.db.get_prompt(p4)["is_pinned"], 0)
        self.assertEqual(self.db.get_prompt(p4)["sort_order"], 3)

    def test_prompt_reorder_rejects_cross_partition_and_other_category(self) -> None:
        cat = self.db.create_category("甲类")
        other_cat = self.db.create_category("乙类")
        p1 = self.db.create_prompt(cat, "一")
        p2 = self.db.create_prompt(cat, "二")
        p3 = self.db.create_prompt(cat, "三")
        p4 = self.db.create_prompt(cat, "四")
        q1 = self.db.create_prompt(other_cat, "别类")
        self.db.set_prompt_pinned(p2, True)
        self.db.set_prompt_pinned(p4, True)
        self.assertEqual(self._prompt_titles(cat), ["二", "四", "一", "三"])
        snapshot = self._prompt_orders(cat)

        with self.assertRaises(ValueError):
            self.db.reorder_prompts(cat, True, [p4, p1])
        with self.assertRaises(ValueError):
            self.db.reorder_prompts(cat, True, [p4, p2, p1])
        with self.assertRaises(ValueError):
            self.db.reorder_prompts(cat, False, [p3, p1, q1])
        with self.assertRaises(ValueError):
            self.db.reorder_prompts(cat, False, [p1, p1, p3])
        self.assertEqual(self._prompt_orders(cat), snapshot)

        self.assertTrue(self.db.reorder_prompts(cat, True, [p4, p2]))
        self.assertEqual(self._prompt_titles(cat), ["四", "二", "一", "三"])
        self.assertTrue(self.db.reorder_prompts(cat, False, [p3, p1]))
        self.assertEqual(self._prompt_titles(cat), ["四", "二", "三", "一"])
        self.assertEqual(self._prompt_titles(other_cat), ["别类"])
        self.assertEqual(self.db.get_prompt(q1)["sort_order"], 0)
        self.assertFalse(self.db.reorder_prompts(999_999, False, []))

        self.db.close()
        reopened = Database(self.db_path)
        self.addCleanup(reopened.close)
        self.assertEqual(
            [row["title"] for row in reopened.list_prompts(cat)],
            ["四", "二", "三", "一"],
        )

    # ---------- 搬家 ----------

    def test_move_prompt_keeps_pin_and_appends_to_matching_target_partition(self) -> None:
        source = self.db.create_category("来源")
        target = self.db.create_category("目标")
        s_pin1 = self.db.create_prompt(
            source, "来源置顶1", "s1.jpg", r"C:\s1.png", "s1.png"
        )
        s_pin2 = self.db.create_prompt(source, "来源置顶2")
        s_normal = self.db.create_prompt(
            source, "来源普通", "s3.jpg", r"C:\s3.png", "s3.png"
        )
        t_pin = self.db.create_prompt(target, "目标置顶")
        t_normal1 = self.db.create_prompt(target, "目标普通1")
        t_normal2 = self.db.create_prompt(target, "目标普通2")
        self.db.update_prompt_text(s_normal, "搬家不能改正文")
        self.db.set_prompt_pinned(s_pin1, True)
        self.db.set_prompt_pinned(s_pin2, True)
        self.db.set_prompt_pinned(t_pin, True)
        self.assertEqual(self._prompt_titles(source), ["来源置顶1", "来源置顶2", "来源普通"])
        self.assertEqual(self._prompt_titles(target), ["目标置顶", "目标普通1", "目标普通2"])

        # 普通条目追加到目标普通区末尾。
        self.assertTrue(self.db.move_prompt(s_normal, target))
        self.assertEqual(
            self._prompt_titles(target),
            ["目标置顶", "目标普通1", "目标普通2", "来源普通"],
        )
        moved_normal = self.db.get_prompt(s_normal)
        self.assertEqual(moved_normal["category_id"], target)
        self.assertEqual(moved_normal["is_pinned"], 0)
        self.assertEqual(moved_normal["sort_order"], 3)
        self.assertEqual(moved_normal["prompt_text"], "搬家不能改正文")
        self.assertEqual(moved_normal["preview_filename"], "s3.jpg")
        self.assertEqual(moved_normal["original_filename"], "s3.png")
        self.assertEqual(self._prompt_titles(source), ["来源置顶1", "来源置顶2"])
        self.assertEqual(
            self._prompt_orders(source), [(s_pin1, 1, 0), (s_pin2, 1, 1)]
        )
        self.assertEqual(self.db.get_category(source)["subdirectory_count"], 2)
        self.assertEqual(self.db.get_category(target)["subdirectory_count"], 4)

        # 置顶条目追加到目标置顶区末尾（在目标普通区之前）。
        self.assertTrue(self.db.move_prompt(s_pin1, target))
        self.assertEqual(
            self._prompt_titles(target),
            ["目标置顶", "来源置顶1", "目标普通1", "目标普通2", "来源普通"],
        )
        moved_pin = self.db.get_prompt(s_pin1)
        self.assertEqual(moved_pin["category_id"], target)
        self.assertEqual(moved_pin["is_pinned"], 1)
        self.assertEqual(moved_pin["sort_order"], 1)
        self.assertEqual(moved_pin["original_filename"], "s1.png")
        self.assertEqual(self._prompt_titles(source), ["来源置顶2"])
        self.assertEqual(self.db.get_prompt(s_pin2)["sort_order"], 0)
        self.assertIsNotNone(self.db.get_prompt(t_normal1))
        self.assertIsNotNone(self.db.get_prompt(t_normal2))

    def test_move_prompt_rejects_same_or_missing_target_without_partial_changes(self) -> None:
        source = self.db.create_category("来源")
        target = self.db.create_category("目标")
        prompt_id = self.db.create_prompt(source, "条目")
        before = self._prompt_orders(source)
        with self.assertRaises(ValueError):
            self.db.move_prompt(prompt_id, source)
        with self.assertRaises(ValueError):
            self.db.move_prompt(prompt_id, 999_999)
        self.assertFalse(self.db.move_prompt(999_999, target))
        self.assertEqual(self._prompt_orders(source), before)
        self.assertEqual(self._prompt_titles(target), [])

    # ---------- 迁移后删除主目录 ----------

    def test_migrate_all_then_delete_preserves_pin_order_metadata_and_target_counts(self) -> None:
        source = self.db.create_category("待删主目录")
        target = self.db.create_category("接收主目录")
        s_pin1 = self.db.create_prompt(
            source, "迁移置顶1", "sp1.jpg", r"C:\sp1.png", "sp1.png"
        )
        s_normal1 = self.db.create_prompt(
            source, "迁移普通1", "sn1.jpg", r"C:\sn1.png", "sn1.png"
        )
        s_pin2 = self.db.create_prompt(source, "迁移置顶2", "sp2.jpg", "", "")
        s_normal2 = self.db.create_prompt(source, "迁移普通2", "sn2.jpg", "", "")
        t_pin = self.db.create_prompt(target, "原有置顶")
        t_normal = self.db.create_prompt(target, "原有普通")
        self.db.update_prompt_text(s_pin2, "迁移保留正文")
        for pid in (s_pin1, s_pin2, t_pin):
            self.db.set_prompt_pinned(pid, True)
        self.assertEqual(
            self._prompt_titles(source),
            ["迁移置顶1", "迁移置顶2", "迁移普通1", "迁移普通2"],
        )
        self.assertEqual(self._prompt_titles(target), ["原有置顶", "原有普通"])

        self.assertTrue(
            self.db.migrate_prompts_and_delete_category(source, target)
        )
        self.assertIsNone(self.db.get_category(source))
        self.assertEqual(
            self._prompt_titles(target),
            [
                "原有置顶",
                "迁移置顶1",
                "迁移置顶2",
                "原有普通",
                "迁移普通1",
                "迁移普通2",
            ],
        )
        self.assertEqual(
            self._prompt_orders(target),
            [
                (t_pin, 1, 0),
                (s_pin1, 1, 1),
                (s_pin2, 1, 2),
                (t_normal, 0, 3),
                (s_normal1, 0, 4),
                (s_normal2, 0, 5),
            ],
        )
        self.assertEqual(self.db.get_prompt(s_pin1)["preview_filename"], "sp1.jpg")
        self.assertEqual(self.db.get_prompt(s_pin2)["prompt_text"], "迁移保留正文")
        self.assertEqual(self.db.get_prompt(s_normal1)["original_filename"], "sn1.png")
        self.assertEqual(self.db.get_category(target)["subdirectory_count"], 6)

    def test_migrate_errors_are_atomic_and_missing_source_returns_false(self) -> None:
        source = self.db.create_category("来源")
        target = self.db.create_category("目标")
        first = self.db.create_prompt(source, "不能丢")
        self.db.set_prompt_pinned(first, True)
        with self.assertRaises(ValueError):
            self.db.migrate_prompts_and_delete_category(source, source)
        with self.assertRaises(ValueError):
            self.db.migrate_prompts_and_delete_category(source, 999_999)
        self.assertFalse(
            self.db.migrate_prompts_and_delete_category(999_999, target)
        )
        self.assertEqual(self._prompt_titles(source), ["不能丢"])
        self.assertEqual(self.db.get_prompt(first)["is_pinned"], 1)
        self.assertEqual(self._prompt_titles(target), [])

    # ---------- 全局搜索 ----------

    def _search_fixture(self):
        summer = self.db.create_category("Summer Dress")
        hanfu = self.db.create_category("Élégant 汉服")
        other = self.db.create_category("Other")
        p1 = self.db.create_prompt(
            summer,
            "白色蕾丝长裙",
            "lookbook.jpg",
            r"C:\原图\Lookbook_WHITE.PNG",
            "Lookbook_WHITE.PNG",
        )
        p2 = self.db.create_prompt(
            hanfu,
            "月白齐胸襦裙",
            "moon.jpg",
            r"C:\原图\White_Moon.PNG",
            "White_Moon.PNG",
        )
        p3 = self.db.create_prompt(other, "通勤 white shirt")
        self.db.update_prompt_text(p1, "forbidden_body_token_ABC 只存在于正文")
        self.db.update_prompt_text(p2, "forbidden_body_token_ABC 也只在正文")
        return summer, hanfu, other, p1, p2, p3

    def test_search_exactly_three_fields_case_insensitive_and_never_prompt_text(self) -> None:
        summer, hanfu, other, p1, p2, p3 = self._search_fixture()

        # 主目录命中不自动带出其全部次目录。
        result = self.db.search("dReSs")
        self.assertEqual([row["id"] for row in result["categories"]], [summer])
        self.assertEqual(result["prompts"], [])

        # 标题 + 原文件名命中，按主目录/次目录默认顺序分区给出。
        result = self.db.search("  WHITE  ")
        self.assertEqual([row["id"] for row in result["prompts"]], [p1, p2, p3])
        self.assertEqual(result["categories"], [])
        self.assertEqual(result["prompts"][0]["category_name"], "Summer Dress")
        self.assertEqual(result["prompts"][1]["category_name"], "Élégant 汉服")

        # Unicode 大小写折叠（带重音字母）也能命中。
        result = self.db.search("élégant")
        self.assertEqual([row["id"] for row in result["categories"]], [hanfu])
        self.assertEqual(result["prompts"], [])

        # 父目录名命中“汉服”，不代表次目录自己命中“汉服”。
        result = self.db.search("汉服")
        self.assertEqual([row["id"] for row in result["categories"]], [hanfu])
        self.assertEqual(result["prompts"], [])

        # 次目录标题与 original_filename 单独命中。
        self.assertEqual(
            [row["id"] for row in self.db.search("长裙")["prompts"]], [p1]
        )
        self.assertEqual(
            [row["id"] for row in self.db.search("lookbook_white")["prompts"]],
            [p1],
        )
        self.assertEqual(
            [row["id"] for row in self.db.search("moon")["prompts"]], [p2]
        )

        # 正文里的唯一口令无论原样或大小写搜索都必须零命中。
        for query in (
            "forbidden_body_token_ABC",
            "FORBIDDEN_BODY_TOKEN_ABC",
            "只存在于正文",
            "也只在正文",
        ):
            with self.subTest(query=query):
                result = self.db.search(query)
                self.assertEqual(result, {"categories": [], "prompts": []})

        # %、_ 是普通字符，不是 SQL 通配符。
        self.assertEqual(self.db.search("%"), {"categories": [], "prompts": []})
        self.assertEqual(self.db.search("Look%")["prompts"], [])
        self.assertEqual(
            [row["id"] for row in self.db.search("_")["prompts"]], [p1, p2]
        )

        # 空串、纯空白不搜索。
        self.assertEqual(self.db.search(""), {"categories": [], "prompts": []})
        self.assertEqual(self.db.search("   \t"), {"categories": [], "prompts": []})

        # original_path 不是搜索字段：仅出现在原路径中的词不命中。
        self.assertEqual(self.db.search("原图")["prompts"], [])
        self.assertEqual(self.db.search("Other")["categories"][0]["id"], other)

    def test_search_results_follow_pinned_default_order(self) -> None:
        first = self.db.create_category("matching one")
        second = self.db.create_category("matching two")
        prompt_a = self.db.create_prompt(first, "matching prompt A")
        prompt_b = self.db.create_prompt(first, "matching prompt B")
        prompt_c = self.db.create_prompt(second, "matching prompt C")
        self.db.set_category_pinned(second, True)
        self.db.set_prompt_pinned(prompt_b, True)
        result = self.db.search("matching")
        self.assertEqual(
            [row["id"] for row in result["categories"]], [second, first]
        )
        self.assertEqual(
            [row["id"] for row in result["prompts"]],
            [prompt_c, prompt_b, prompt_a],
        )


if __name__ == "__main__":
    unittest.main()
