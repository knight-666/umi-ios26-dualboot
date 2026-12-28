import unittest
from unittest.mock import patch

from tools.check_umi_dma import DISPLAY, compare, normalize
from tools.probe_android import DMA_DEVICES, collect_dma
from tools.run_dma_probe import expand, verify


class DmaTests(unittest.TestCase):
    def test_wrong_device_stops_before_sysfs(self):
        reads = []
        with self.assertRaises(ValueError):
            collect_dma(lambda *args: reads.append(args) or "other")
        self.assertEqual(reads, [("getprop", "ro.product.device")])

    def test_live_links_are_summarized(self):
        groups = {name: 300 + i for i, name in enumerate(DMA_DEVICES)}
        groups["ufs"] = None

        def read(cmd, path, missing_ok=False):
            if cmd == "getprop":
                return "umi"
            self.assertEqual(cmd, "readlink")
            self.assertTrue(missing_ok)
            self.assertTrue(path.startswith("/sys/bus/platform/devices/"))
            role = next(k for k, v in DMA_DEVICES.items() if v[0] == path.split("/")[-2])
            if path.endswith("/driver"):
                return "../../bus/platform/drivers/" + DMA_DEVICES[role][1]
            self.assertTrue(path.endswith("/iommu_group"))
            return "" if groups[role] is None else f"../../../kernel/iommu_groups/{groups[role]}"

        result = collect_dma(read)
        self.assertTrue(all(result["expected_driver_visible"].values()))
        self.assertFalse(result["group_visible"]["ufs"])
        self.assertTrue(result["five_distinct_client_groups"])
        self.assertNotIn(str(groups["usb"]), str(result))
        groups["usb"] = groups["gpu_user"]
        self.assertFalse(collect_dma(read)["five_distinct_client_groups"])
        groups["display"] = None
        self.assertIsNone(collect_dma(read)["five_distinct_client_groups"])

    def test_rows_do_not_depend_on_phandle_values(self):
        a = normalize({"node": [77, 5, 1, 77, 4, 0]}, {77: 1})
        b = normalize({"node": [88, 4, 0, 88, 5, 1]}, {88: 1})
        self.assertEqual(a, b)
        self.assertEqual(expand(a), {(1, 4): {1}, (1, 5): {1}})

    def test_unknown_provider_or_malformed_rows(self):
        for cells in ([], [11, 1], [21, 0, 0], [11, 0x10000, 0], [11, 0, 0x10000]):
            with self.subTest(cells=cells), self.assertRaises(ValueError):
                normalize({"node": cells}, {11: 1})
        with self.assertRaises(ValueError):
            normalize({DISPLAY + "sec_cb": [11, 0, 0]}, {11: 2})
        with self.assertRaises(ValueError):
            normalize({"node": [11, 0, 0] * 257}, {11: 1})

    def test_collisions_and_independent_controllers(self):
        rows = [(1, 1, 8, 2), (1, 2, 10, 0), (2, 3, 10, 0)]
        owners = expand(rows)
        self.assertEqual(owners[1, 10], {1, 2})
        self.assertEqual(owners[2, 10], {3})
        with self.assertRaises(ValueError):
            expand([(1, 1, 1, 0xffff)])
        with self.assertRaises(ValueError):
            verify(b"", bytes(17))

    @patch("tools.check_umi_dma.check_tree", return_value=True)
    @patch("tools.check_umi_dma.inspect", side_effect=[("first",), ("second",)])
    def test_differing_references_are_not_merged(self, inspect, check):
        with self.assertRaisesRegex(ValueError, "disagree"):
            compare([bytes(64), bytes(64)])
