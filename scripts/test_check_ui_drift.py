"""Tests for scripts/check_ui_drift.py. Run: python3 -m unittest scripts.test_check_ui_drift"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_ui_drift as d  # noqa: E402


class ScanTextTests(unittest.TestCase):
    def test_raw_elements_counted_outside_ui_only(self):
        src = "<label>a</label><input /><select></select><textarea/><Input /><Label/>"
        self.assertEqual(d.scan_text(src, "pages/X.tsx"), {"raw_element": 4})
        self.assertEqual(d.scan_text(src, "components/ui/input.tsx"), {})

    def test_fixed_height_only_on_control_tags(self):
        src = '<Input className="h-8 w-full" /><div className="h-8" /><Button\n  size="sm"\n  className={cn("x", "h-10")}\n/>'
        self.assertEqual(d.scan_text(src, "a.tsx"), {"fixed_height": 2})

    def test_fixed_height_ignores_min_max_and_other_sizes(self):
        src = '<Input className="min-h-8 max-h-9 h-12 h-6.5 h-control-md sm:h-7" />'
        self.assertEqual(d.scan_text(src, "a.tsx"), {"fixed_height": 1})

    def test_fixed_height_in_ui_still_counted(self):
        self.assertEqual(d.scan_text('<Button className="h-9" />', "components/ui/x.tsx"), {"fixed_height": 1})

    def test_text_px_and_style(self):
        src = '<p className="text-[11px] text-[0.8rem]" style={{ width: 4 }} /><i style={{a:1}} />'
        self.assertEqual(d.scan_text(src, "a.tsx"), {"text_px": 1, "inline_style": 2})

    def test_hex_only_in_strings_of_tsx(self):
        src = 'const a = "#fff"; const b = `bg-[#12ab34]`; <a href="#section-one"/> // #abcdef\n/* "#000" */'
        self.assertEqual(d.scan_text(src, "a.tsx"), {"hex_colour": 2})
        self.assertEqual(d.scan_text(src, "a.ts"), {})

    def test_left_accent_with_status_colour_fails(self):
        for cls in ("border-l-2 border-destructive", "rounded-r border-l-4 border-primary bg-primary/5", "border-l-[3px] border-good/40"):
            self.assertEqual(d.scan_text(f'<div className="{cls}" />', "a.tsx"), {"left_accent": 1}, cls)

    def test_left_accent_pass_fixtures(self):
        for cls in ("border border-destructive/30", "border-l-2 border-line", "border-l px-2 text-steel", "border-t-2 border-primary",
                    "border-l-0 border-red-500", "border-l-2 border-transparent", "border-l border-l-transparent"):
            self.assertEqual(d.scan_text(f'<div className="{cls}" />', "a.tsx"), {}, cls)

    def test_bypass_logical_start_width(self):
        for cls in ("border-s-2 border-destructive", "border-s-4 border-primary", "border-s border-warning", "border-s-[3px] border-good"):
            self.assertEqual(d.scan_text(f'<div className="{cls}" />', "a.tsx"), {"left_accent": 1}, cls)

    def test_bypass_side_colour_form(self):
        for cls in ("border-l-2 border-l-destructive", "border-l-4 border-l-red-500", "border-s-2 border-s-amber-500/50"):
            self.assertEqual(d.scan_text(f'<div className="{cls}" />', "a.tsx"), {"left_accent": 1}, cls)

    def test_bypass_status_palette_colours(self):
        for c in ("rose-500", "emerald-600", "red-500", "amber-400", "orange-500", "green-500", "yellow-300", "signal", "signal/50", "success", "info", "danger"):
            self.assertEqual(d.scan_text(f'<div className="border-l-2 border-{c}" />', "a.tsx"), {"left_accent": 1}, c)

    def test_bypass_variant_prefixes(self):
        for cls in ("hover:border-l-2 hover:border-rose-500", "data-[active=true]:border-l-2 data-[active=true]:border-emerald-500",
                    "md:border-s-4 dark:border-red-400"):
            self.assertEqual(d.scan_text(f'<div className="{cls}" />', "a.tsx"), {"left_accent": 1}, cls)

    def test_bypass_classes_split_across_cn_args(self):
        srcs = (
            "<div className={cn('border-l-2', active && 'border-rose-500')} />",
            "<div className={clsx('pl-2', 'border-s-4', { 'border-destructive': bad })} />",
            "<div className={cn('border-l-2 pl-2',\n  tone === 'x' ? 'border-amber-500' : 'border-line')} />",
            "const v = cva('border-l-4', { variants: { t: { bad: 'border-red-500' } } });",
        )
        for src in srcs:
            self.assertEqual(d.scan_text(src, "a.tsx"), {"left_accent": 1}, src)

    def test_cn_without_start_border_or_status_passes(self):
        self.assertEqual(d.scan_text("<div className={cn('border-l-2', on && 'border-line')} />", "a.tsx"), {})
        self.assertEqual(d.scan_text("<div className={cn('border', on && 'border-rose-500')} />", "a.tsx"), {})

    def test_signal_lamp_only_in_explicit_allowlist(self):
        src = '<div className="border-l-2 border-signal" />'
        self.assertEqual(d.scan_text(src, "pages/New.tsx"), {"left_accent": 1})
        allowed = next(iter(d.SIGNAL_LAMP_ALLOWLIST))
        self.assertEqual(d.scan_text(src, allowed), {})
        # the allowlist never covers a status colour
        self.assertEqual(d.scan_text('<div className="border-l-2 border-rose-500" />', allowed), {"left_accent": 1})
        self.assertEqual(d.scan_text("<div className={cn('border-l-2', on && 'border-signal')} />", allowed), {})

    def test_left_accent_ignored_in_css_and_ts(self):
        src = '"border-l-2 border-destructive"'
        self.assertEqual(d.scan_text(src, "a.ts"), {})

    def test_comments_ignored(self):
        src = "// <label> text-[10px]\n/* <input style={{}} */\n<div/>"
        self.assertEqual(d.scan_text(src, "a.tsx"), {})

    def test_is_scanned(self):
        self.assertTrue(d.is_scanned("pages/A.tsx"))
        self.assertFalse(d.is_scanned("pages/A.test.tsx"))
        self.assertFalse(d.is_scanned("pages/__tests__/A.tsx"))
        self.assertFalse(d.is_scanned("types.d.ts"))
        self.assertFalse(d.is_scanned("index.css"))


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.src = root / "src"
        (self.src / "pages").mkdir(parents=True)
        self.base = root / "base.json"
        self.page = self.src / "pages" / "A.tsx"
        self.page.write_text('<label>x</label><p className="text-[10px]"/>')

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = d.main(["--src", str(self.src), "--baseline", str(self.base), *args])
        return rc, out.getvalue(), err.getvalue()

    def test_missing_baseline_fails_then_update_creates(self):
        self.assertEqual(self.run_cli()[0], 1)
        self.assertEqual(self.run_cli("--update")[0], 0)
        self.assertEqual(self.run_cli()[0], 0)
        data = json.loads(self.base.read_text())
        self.assertEqual(data["files"]["pages/A.tsx"], {"raw_element": 1, "text_px": 1})

    def test_increase_fails_with_grouped_report(self):
        self.run_cli("--update")
        self.page.write_text('<label/><label/><p className="text-[10px]"/>')
        rc, _, err = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertIn("pages/A.tsx", err)
        self.assertIn("raw_element: 1 -> 2", err)
        self.assertNotIn("text_px: 1 -> ", err)

    def test_new_file_with_counts_fails_clean_new_file_passes(self):
        self.run_cli("--update")
        (self.src / "pages" / "B.tsx").write_text("<div/>")
        self.assertEqual(self.run_cli()[0], 0)
        (self.src / "pages" / "B.tsx").write_text('<div style={{a: 1}} />')
        rc, _, err = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertIn("pages/B.tsx", err)

    def test_decrease_passes_and_update_ratchets(self):
        self.run_cli("--update")
        self.page.write_text("<div/>")
        rc, out, _ = self.run_cli()
        self.assertEqual(rc, 0)
        self.assertIn("--update", out)
        self.assertEqual(self.run_cli("--update")[0], 0)
        self.assertEqual(json.loads(self.base.read_text())["files"], {})

    def test_update_refuses_increase_unless_force(self):
        self.run_cli("--update")
        before = self.base.read_text()
        self.page.write_text('<label/><label/><p className="text-[10px]"/>')
        rc, _, err = self.run_cli("--update")
        self.assertEqual(rc, 1)
        self.assertIn("Refusing", err)
        self.assertEqual(self.base.read_text(), before)
        self.assertEqual(self.run_cli("--update", "--force")[0], 0)
        self.assertEqual(self.run_cli()[0], 0)

    def test_list(self):
        rc, out, _ = self.run_cli("--list")
        self.assertEqual(rc, 0)
        self.assertIn("pages/A.tsx\traw_element=1 text_px=1", out)
        self.assertIn("TOTAL", out)


if __name__ == "__main__":
    unittest.main()
