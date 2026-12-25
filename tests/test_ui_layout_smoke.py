"""AIpet UI 布局几何冒烟测试与图标校验（零网络，离屏 PySide6）。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config import ConfigManager
from i18n import LANG_EN, LANG_ZH


def _find_label_overlaps(root_widget, scope: str):
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtWidgets import QLabel

    labels = []
    for lbl in root_widget.findChildren(QLabel):
        if not lbl.isVisible() or not lbl.text().strip():
            continue
        if lbl.width() <= 0 or lbl.height() <= 0:
            continue
        tl = lbl.mapTo(root_widget, QPoint(0, 0))
        labels.append((lbl.objectName() or lbl.text()[:18], QRect(tl, lbl.size()), lbl))

    overlaps = []
    for i in range(len(labels)):
        n1, r1, w1 = labels[i]
        for j in range(i + 1, len(labels)):
            n2, r2, w2 = labels[j]
            if w1.isAncestorOf(w2) or w2.isAncestorOf(w1):
                continue
            inter = r1.intersected(r2)
            if inter.width() > 2 and inter.height() > 2:
                overlaps.append((scope, n1, r1.getRect(), n2, r2.getRect(), inter.getRect()))
    return overlaps


class TestUiLayoutAndIcon(unittest.TestCase):
    def test_app_icon_has_full_multisize_layers(self) -> None:
        ico_path = ROOT_DIR / "assets" / "app_icon.ico"
        self.assertTrue(ico_path.is_file(), f"Missing icon: {ico_path}")
        with Image.open(ico_path) as im:
            sizes = set(im.info.get("sizes") or ())
        expected = {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}
        self.assertTrue(expected.issubset(sizes), f"Icon sizes missing: {expected - sizes}")

    def test_tts_pages_sidebar_and_voice_dialogs_geometry(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QApplication, QFrame

        from aliyun_voice_dialog import AliyunVoiceDialog
        from control_panel import ControlPanel
        from siliconflow_voice_dialog import SiliconFlowVoiceDialog

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as td:
            mgr = ConfigManager(path=Path(td) / "config.json")
            panel = ControlPanel(mgr)
            try:
                panel.resize(1040, 740)
                panel.show()
                panel.switch_page(2)
                app.processEvents()

                # 主窗口与侧边栏品牌图标均已加载
                self.assertFalse(panel.windowIcon().isNull())
                self.assertIsNotNone(panel.lbl_brand_icon.pixmap())
                self.assertFalse(panel.lbl_brand_icon.pixmap().isNull())

                # 侧边栏底部主题/语言按钮在默认与最小尺寸、中英文下均留有底边距
                sidebar = panel.findChild(QFrame, "Sidebar")
                self.assertIsNotNone(sidebar)
                for w, h in ((1040, 740), (860, 600)):
                    for lang in (LANG_ZH, LANG_EN):
                        panel._apply_language(lang, persist=False, show_toast=False)
                        panel.resize(w, h)
                        app.processEvents()
                        bt_bot = panel.btn_theme_toggle.mapTo(
                            sidebar, QPoint(0, panel.btn_theme_toggle.height())
                        ).y()
                        bl_bot = panel.btn_lang_toggle.mapTo(
                            sidebar, QPoint(0, panel.btn_lang_toggle.height())
                        ).y()
                        margin = sidebar.height() - max(bt_bot, bl_bot)
                        self.assertGreaterEqual(margin, 12, f"Sidebar bottom margin={margin} at {w}x{h} {lang}")

                # 切回中文默认尺寸，压测：先展开百炼高级卡片，再切回 Windows / OpenAI / 百炼
                panel._apply_language(LANG_ZH, persist=False, show_toast=False)
                panel.resize(1040, 740)
                app.processEvents()

                panel._apply_tts_engine_ui(2)
                panel.card_ali_adv.set_expanded(True)
                app.processEvents()
                ali_exp_stack_h = panel.tts_stack.height()

                panel._apply_tts_engine_ui(0)
                app.processEvents()
                self.assertLessEqual(panel.tts_stack.height(), 260)
                self.assertLessEqual(panel.card_tts_win.height(), 250)
                self.assertEqual(panel.card_tts_win.width(), panel.card_tts_common.width())

                panel._apply_tts_engine_ui(1)
                app.processEvents()
                self.assertLessEqual(panel.card_oai_adv.height(), 64)
                self.assertLessEqual(panel.card_oai_adv.lbl_summary.height(), 26)
                self.assertLess(panel.tts_stack.height(), ali_exp_stack_h - 100)
                self.assertEqual(panel.card_oai_ch.width(), panel.card_tts_common.width())
                self.assertEqual(panel.card_oai_api.width(), panel.card_tts_common.width())
                self.assertEqual(panel.card_oai_adv.width(), panel.card_tts_common.width())

                # OpenAI 折叠卡片展开后可正常收起并回缩高度
                panel.card_oai_adv.set_expanded(True)
                app.processEvents()
                oai_exp_stack_h = panel.tts_stack.height()
                panel.card_oai_adv.set_expanded(False)
                app.processEvents()
                self.assertLessEqual(panel.card_oai_adv.height(), 64)
                self.assertLess(panel.tts_stack.height(), oai_exp_stack_h - 100)

                panel._apply_tts_engine_ui(2)
                panel.card_ali_adv.set_expanded(False)
                app.processEvents()
                self.assertLessEqual(panel.card_ali_adv.height(), 64)
                self.assertLessEqual(panel.card_ali_adv.lbl_summary.height(), 26)

                # 硅基流动与阿里云百炼两个弹窗在中英文及所有页签下均无标签框重叠
                for lang in (LANG_ZH, LANG_EN):
                    panel._apply_language(lang, persist=False, show_toast=False)
                    with patch("siliconflow_voice_dialog.SiliconFlowVoiceDialog.refresh_voices"):
                        sf = SiliconFlowVoiceDialog(
                            "https://api.siliconflow.cn/v1",
                            "sk-test",
                            "FunAudioLLM/CosyVoice2-0.5B",
                            "light",
                            panel,
                        )
                        sf.show()
                        app.processEvents()
                        self.assertEqual(_find_label_overlaps(sf, f"SF-{lang}"), [])
                        sf._closing = True
                        sf.close()
                    with patch("aliyun_voice_dialog.AliyunVoiceDialog.refresh_voices"):
                        al = AliyunVoiceDialog(
                            "beijing",
                            "ws-1",
                            "",
                            "sk-test",
                            "cosyvoice-v3-flash",
                            "light",
                            panel,
                        )
                        al.show()
                        for tab_idx in (0, 1):
                            al.tabs.setCurrentIndex(tab_idx)
                            app.processEvents()
                            self.assertEqual(_find_label_overlaps(al, f"ALI-{lang}-tab{tab_idx}"), [])
                        al._closing = True
                        al.close()
            finally:
                panel.allow_close_exit()
                panel.close()
                app.processEvents()


if __name__ == "__main__":
    unittest.main()
