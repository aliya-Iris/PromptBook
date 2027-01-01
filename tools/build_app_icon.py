"""把 assets/icon.png 处理成七档尺寸的 Windows 多尺寸图标 assets/app.ico。

只处理项目图标资源，不读取、不写入任何用户 data。
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps

ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_PNG = PROJECT_ROOT / "assets" / "icon.png"
TARGET_ICO = PROJECT_ROOT / "assets" / "app.ico"


def build_app_icon(source: Path = SOURCE_PNG, target: Path = TARGET_ICO) -> Path:
    with Image.open(source) as opened:
        image = ImageOps.exif_transpose(opened)
        if image.mode != "RGBA":
            image = image.convert("RGBA")
        else:
            image = image.copy()

    width, height = image.size
    if width != height:
        # 非正方形：等比缩到能放进正方形的大小，居中补全透明边，不拉伸。
        side = max(width, height)
        square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        square.paste(image, ((side - width) // 2, (side - height) // 2))
        image = square
    elif width < max(ICON_SIZES):
        # 正方形但小于 256 时先按比例放大到最高档，再由 Pillow 生成其余档。
        image = image.resize(
            (max(ICON_SIZES), max(ICON_SIZES)), Image.Resampling.LANCZOS
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(
        target,
        format="ICO",
        sizes=[(size, size) for size in ICON_SIZES],
    )
    return target


if __name__ == "__main__":
    output = build_app_icon()
    print(f"Generated {output} with sizes: {', '.join(map(str, ICON_SIZES))}")
