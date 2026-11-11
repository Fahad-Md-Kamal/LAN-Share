"""Design tokens and the application stylesheet. Change the look here only."""

BG = "#0e1020"
CARD = "#161a30"
BORDER = "#252a4a"
TEXT = "#e9ebff"
MUTED = "#8c93bd"
ACCENT_A = "#7c5cff"
ACCENT_B = "#25c6ff"
GREEN = "#2ee59d"
RED = "#ff5c7a"


def stylesheet() -> str:
    return f"""
* {{ font-family: 'Inter', 'Segoe UI', 'Ubuntu', sans-serif; color: {TEXT}; }}
QDialog {{ background: {BG}; }}
QFrame#card {{
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 rgba(28,33,64,235), stop:1 rgba(20,24,48,235));
    border: 1px solid {BORDER}; border-radius: 22px;
}}
QFrame#tile {{ background: rgba(15,18,38,200); border: 1px solid {BORDER}; border-radius: 14px; }}
QLabel {{ background: transparent; }}
QLabel#tilevalue {{ font-size: 22px; font-weight: 800; color: {TEXT}; }}
QLabel#tilecaption {{ font-size: 11px; color: {MUTED}; font-weight: 600; }}
QLabel#subtitle {{ color: {MUTED}; font-size: 13px; }}
QLabel#section {{ color: {MUTED}; font-size: 11px; font-weight: 700; letter-spacing: 1.5px; }}
QLabel#url {{ font-size: 17px; font-weight: 700; color: {ACCENT_B}; }}
QLabel#hint {{ color: {MUTED}; font-size: 12px; }}
QLabel#pill {{ padding: 5px 14px; border-radius: 13px; font-size: 12px; font-weight: 700;
               background: #2a2f52; color: {MUTED}; }}
QLabel#pill[live="true"] {{ background: rgba(46,229,157,0.15); color: {GREEN}; }}
QLineEdit, QSpinBox, QComboBox {{
    background: #0f1226; border: 1px solid {BORDER}; border-radius: 12px;
    padding: 10px 12px; font-size: 13px; selection-background-color: {ACCENT_A};
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border: 1px solid {ACCENT_A}; }}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color: {MUTED}; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0; }}
QComboBox::drop-down {{ border: none; width: 28px; }}
QComboBox QAbstractItemView {{
    background: {CARD}; border: 1px solid {BORDER}; selection-background-color: {ACCENT_A};
    outline: none; padding: 4px;
}}
QPushButton#ghost {{
    background: #1e2342; border: 1px solid {BORDER}; border-radius: 12px;
    padding: 10px 16px; font-weight: 600; font-size: 13px;
}}
QPushButton#ghost:hover {{ background: #272d55; border-color: {ACCENT_A}; }}
QPushButton#ghost:disabled {{ color: {MUTED}; }}
QPushButton#seg {{
    background: transparent; border: 1px solid {BORDER}; border-radius: 10px;
    padding: 5px 14px; font-size: 12px; font-weight: 700; color: {MUTED};
}}
QPushButton#seg:hover:!checked:enabled {{ border-color: {ACCENT_A}; color: {TEXT}; }}
QPushButton#seg:checked {{
    border: none; color: white;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {ACCENT_A}, stop:1 {ACCENT_B});
}}
QPushButton#seg:disabled {{ color: #4a5075; }}
QPushButton#primary {{
    border: none; border-radius: 14px; padding: 15px; font-size: 15px; font-weight: 800; color: white;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {ACCENT_A}, stop:1 {ACCENT_B});
}}
QPushButton#primary:hover {{
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #8f73ff, stop:1 #4fd2ff);
}}
QPushButton#primary[running="true"] {{
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #ff5c7a, stop:1 #ff8a5c);
}}
QListWidget {{ background: transparent; border: none; outline: none; font-size: 12px; }}
QListWidget::item {{ padding: 6px 4px; border-radius: 8px; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 24px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
"""
