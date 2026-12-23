import math
import os
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QCursor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget

import engines as eng
import pro_tools as pro


class QuickDonutWorker(QThread):
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, file_path: str, target_fmt: str):
        super().__init__()
        self.file_path = file_path
        self.target_fmt = target_fmt

    def run(self):
        try:
            fmt = self.target_fmt.upper()
            if fmt == "ZIP":
                out = pro.create_zip_archive([self.file_path])
            elif fmt == "LOCK":
                raise RuntimeError("Use Full App for password entry.")
            else:
                out = eng.convert_single_file(self.file_path, fmt, "Balanced")
            self.done.emit(out)
        except Exception as exc:
            self.failed.emit(str(exc))


class DonutWheelOverlay(QWidget):
    open_full_app = Signal(str)

    def __init__(self, file_path: str, parent=None):
        super().__init__(parent)
        self.file_path = file_path
        self.ext_label = Path(file_path).suffix.lstrip(".").upper() or "FILE"
        self.cat = eng.detect_category(file_path)

        # Pick up to 6 best target formats for the 6 radial petals
        raw_targets = list(eng.TARGETS_BY_CATEGORY.get(self.cat, []))
        # Remove same format as input
        targets = [t for t in raw_targets if t.upper() != self.ext_label]
        if len(targets) < 6 and "ZIP" not in targets:
            targets.append("ZIP")
        self.slices = targets[:6] if targets else ["ZIP"]

        self.size_px = 360
        self.center = QPointF(self.size_px / 2, self.size_px / 2)
        self.r_inner = 64.0
        self.r_outer = 160.0
        self.hovered_idx = -1
        self.hover_center = False
        self.state_mode = "ready"  # ready | working | done | error
        self.status_msg = ""

        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(self.size_px, self.size_px)
        self.setMouseTracking(True)

        # Position centered right at mouse cursor (clamped inside screen)
        cursor_pos = QCursor.pos()
        screen = QApplication.screenAt(cursor_pos) or QApplication.primaryScreen()
        geo = screen.availableGeometry()
        x = max(geo.left() + 8, min(cursor_pos.x() - self.size_px // 2, geo.right() - self.size_px - 8))
        y = max(geo.top() + 8, min(cursor_pos.y() - self.size_px // 2, geo.bottom() - self.size_px - 8))
        self.move(x, y)

    def _slice_angles(self, idx: int):
        n = len(self.slices)
        step = 360.0 / n
        gap = 4.5
        # Start from top (90 deg) centered on slice 0
        start_deg = 90.0 - step / 2.0 - idx * step + gap / 2.0
        span_deg = -(step - gap)
        return start_deg, span_deg

    def _build_wedge_path(self, start_deg: float, span_deg: float) -> QPainterPath:
        outer_rect = QRectF(
            self.center.x() - self.r_outer,
            self.center.y() - self.r_outer,
            self.r_outer * 2,
            self.r_outer * 2,
        )
        inner_rect = QRectF(
            self.center.x() - self.r_inner - 6,
            self.center.y() - self.r_inner - 6,
            (self.r_inner + 6) * 2,
            (self.r_inner + 6) * 2,
        )
        path = QPainterPath()
        rad_start = math.radians(start_deg)
        p0 = QPointF(
            self.center.x() + (self.r_inner + 6) * math.cos(rad_start),
            self.center.y() - (self.r_inner + 6) * math.sin(rad_start),
        )
        path.moveTo(p0)
        path.arcTo(outer_rect, start_deg, span_deg)
        path.arcTo(inner_rect, start_deg + span_deg, -span_deg)
        path.closeSubpath()
        return path

    def _hit_test(self, pos: QPointF):
        dx = pos.x() - self.center.x()
        dy = -(pos.y() - self.center.y())  # Qt Y is inverted
        dist = math.hypot(dx, dy)
        if dist <= self.r_inner:
            return -1, True
        if self.r_inner + 6 <= dist <= self.r_outer:
            ang = math.degrees(math.atan2(dy, dx)) % 360.0
            n = len(self.slices)
            step = 360.0 / n
            # Convert angle relative to top-center slice 0
            rel = (90.0 + step / 2.0 - ang) % 360.0
            idx = int(rel // step) % n
            return idx, False
        return -1, False

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)

        # Draw radial petals
        for idx, fmt in enumerate(self.slices):
            start_deg, span_deg = self._slice_angles(idx)
            path = self._build_wedge_path(start_deg, span_deg)

            is_hover = (idx == self.hovered_idx and self.state_mode == "ready")
            if is_hover:
                fill = QColor(108, 99, 255, 232)
                border = QColor(165, 166, 246, 230)
            else:
                fill = QColor(24, 24, 30, 224)
                border = QColor(255, 255, 255, 28)

            p.setBrush(QBrush(fill))
            p.setPen(QPen(border, 1.5))
            p.drawPath(path)

            # Label in center of petal
            mid_rad = math.radians(start_deg + span_deg / 2.0)
            r_mid = (self.r_inner + 6 + self.r_outer) / 2.0
            tx = self.center.x() + r_mid * math.cos(mid_rad)
            ty = self.center.y() - r_mid * math.sin(mid_rad)

            p.setPen(QColor("#ffffff"))
            p.setFont(QFont("Segoe UI", 12, QFont.Bold))
            text_rect = QRectF(tx - 45, ty - 16, 90, 32)
            p.drawText(text_rect, Qt.AlignCenter, fmt)

        # Draw center dark circle
        c_fill = QColor(34, 34, 44, 244) if self.hover_center else QColor(22, 22, 27, 242)
        c_border = QColor(234, 179, 8, 210) if self.hover_center else QColor(255, 255, 255, 36)
        if self.state_mode == "done":
            c_border = QColor(52, 211, 153, 240)
        elif self.state_mode == "error":
            c_border = QColor(248, 113, 113, 240)

        p.setBrush(QBrush(c_fill))
        p.setPen(QPen(c_border, 1.8))
        p.drawEllipse(self.center, self.r_inner, self.r_inner)

        # Center text
        if self.state_mode == "ready":
            p.setPen(QColor("#ffffff"))
            p.setFont(QFont("Segoe UI", 11, QFont.Bold))
            p.drawText(QRectF(self.center.x() - 56, self.center.y() - 34, 112, 24), Qt.AlignCenter, f"1 × {self.ext_label}")

            p.setPen(QColor("#a1a1b5"))
            p.setFont(QFont("Segoe UI", 9))
            p.drawText(QRectF(self.center.x() - 56, self.center.y() - 8, 112, 20), Qt.AlignCenter, "Esc to close")

            p.setPen(QColor("#facc15" if self.hover_center else "#9ca3af"))
            p.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
            p.drawText(QRectF(self.center.x() - 56, self.center.y() + 14, 112, 20), Qt.AlignCenter, "⚙ Open App")

        elif self.state_mode == "working":
            p.setPen(QColor("#facc15"))
            p.setFont(QFont("Segoe UI", 10, QFont.Bold))
            p.drawText(QRectF(self.center.x() - 56, self.center.y() - 16, 112, 32), Qt.AlignCenter, "⏳ Converting...")

        elif self.state_mode == "done":
            p.setPen(QColor("#34d399"))
            p.setFont(QFont("Segoe UI", 12, QFont.Bold))
            p.drawText(QRectF(self.center.x() - 56, self.center.y() - 18, 112, 36), Qt.AlignCenter, "✓ Done!")

        elif self.state_mode == "error":
            p.setPen(QColor("#f87171"))
            p.setFont(QFont("Segoe UI", 10, QFont.Bold))
            p.drawText(QRectF(self.center.x() - 56, self.center.y() - 18, 112, 36), Qt.AlignCenter, "✕ Error")

    def mouseMoveEvent(self, event):
        idx, in_center = self._hit_test(event.position())
        if idx != self.hovered_idx or in_center != self.hover_center:
            self.hovered_idx = idx
            self.hover_center = in_center
            self.setCursor(Qt.PointingHandCursor if (idx >= 0 or in_center) else Qt.ArrowCursor)
            self.update()

    def mousePressEvent(self, event):
        if self.state_mode != "ready":
            return
        idx, in_center = self._hit_test(event.position())
        if in_center:
            self.open_full_app.emit(self.file_path)
            self.close()
        elif 0 <= idx < len(self.slices):
            fmt = self.slices[idx]
            self.state_mode = "working"
            self.update()
            self.worker = QuickDonutWorker(self.file_path, fmt)
            self.worker.done.connect(self._on_done)
            self.worker.failed.connect(self._on_err)
            self.worker.start()
        else:
            self.close()

    def _on_done(self, out_path: str):
        self.state_mode = "done"
        self.update()
        QTimer.singleShot(1100, self.close)

    def _on_err(self, err: str):
        self.state_mode = "error"
        self.status_msg = err
        self.update()
        QTimer.singleShot(1800, self.close)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()
