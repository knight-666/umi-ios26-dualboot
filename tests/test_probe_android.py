import unittest

from tools.probe_android import REFERENCE_BUILD, REFERENCE_DARWIN, collect, collect_features, evaluate


class ProbeTests(unittest.TestCase):
    def test_features_distinguish_missing_rows_and_exact_tokens(self):
        report = "processor: 0\nFeatures: fp notpaca\nprocessor: 4\nprocessor: 7\nFeatures: paca pacg"
        result = collect_features(lambda *args: "umi" if args[0] == "getprop" else report)
        self.assertEqual(result["cpu_rows"], 3)
        self.assertEqual(result["feature_rows"], 2)
        self.assertEqual(result["rows_reporting"], {"paca": [7], "pacg": [7]})

    def test_reject_ambiguous_cpu_info(self):
        for report in ("processor: 9", "processor: 0\nprocessor: 0", "Features: fp",
                       "processor: 0\nFeatures: fp\nFeatures: pacg"):
            with self.assertRaises(ValueError):
                collect_features(lambda *args: "umi" if args[0] == "getprop" else report)
        calls = []
        with self.assertRaises(ValueError):
            collect_features(lambda *args: calls.append(args) or "other")
        self.assertEqual(calls, [("getprop", "ro.product.device")])

    def setUp(self):
        self.props = {"ro.product.device": "umi", "ro.build.version.incremental": REFERENCE_BUILD}
        self.links = {"boot": "/dev/block/example1", "recovery": "/dev/block/example2",
                      "userdata": "/dev/block/example3", "darwin": REFERENCE_DARWIN}

    def test_reference_node_collision(self):
        self.links["userdata"] = REFERENCE_DARWIN
        self.links.pop("darwin")
        issues = evaluate(self.props, self.links)
        self.assertIn("reference_darwin_node_is_android_userdata", issues)
        self.assertIn("darwin_link_not_visible", issues)

    def test_alias_and_build(self):
        self.props["ro.build.version.incremental"] = "different"
        self.links["darwin"] = self.links["boot"]
        issues = evaluate(self.props, self.links)
        self.assertIn("android_build_differs_from_reference_or_unknown", issues)
        self.assertIn("darwin_aliases_android_partition", issues)

    def test_unsupported_device_stops_immediately(self):
        calls = []

        def read(*args):
            calls.append(args)
            return "other"

        with self.assertRaises(ValueError):
            collect(read)
        self.assertEqual(calls, [("getprop", "ro.product.device")])

    def test_inventory_reads_only(self):
        def read(command, name, missing_ok=False):
            if command == "getprop":
                return self.props.get(name, "")
            if command == "readlink":
                self.assertTrue(missing_ok)
                self.assertTrue(name.startswith("/dev/block/by-name/"))
                return self.links.get(name.split("/")[-1], "")
            self.assertEqual((command, name), ("wm", "size"))
            return "Physical size: 1080x2340\nOverride size: 900x1950"

        report = collect(read)
        self.assertEqual(report["reference_conflicts"], [])
        self.assertEqual(report["display_pixels"], "1080x2340")
        self.assertIn("inventory only", report["scope"])
