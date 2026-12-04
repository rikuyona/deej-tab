"""アプリのアイコン描画 (トレイ・exe・設定画面・拡張機能で共通)"""

ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
ICON_RED = (255, 77, 77)       # 実機のスライダー LED の赤 (ui.html の --accent)
ICON_GRAY = (128, 134, 148)    # デバイス未接続


def app_icon(size=256, lit=True):
    """アプリのアイコン: スライダー3本。つまみより下は LED が光っている。
    64 マスの座標で描き、8 倍で描いてから縮める。小さいサイズは線を太く・飾りを省く。
    lit=False はデバイス未接続 (つまみを灰色にして光らせない)"""
    from PIL import Image, ImageDraw, ImageFilter
    small = size <= 24
    detail = size >= 48
    ss = 8
    S = size * ss
    k = S / 64
    knob = ICON_RED if lit else ICON_GRAY

    def box(x0, y0, x1, y1):
        return [round(x0 * k), round(y0 * k), round(x1 * k), round(y1 * k)]

    def layer(draw, blur=0):
        """半透明の図形は別の層に描いて重ねる (ImageDraw は直接描くと透明度が混ざらないため)"""
        nonlocal img
        over = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        draw(ImageDraw.Draw(over))
        if blur:
            over = over.filter(ImageFilter.GaussianBlur(blur * k))
            over.putalpha(Image.composite(over.getchannel("A"), Image.new("L", (S, S), 0), mask))
        img = Image.alpha_composite(img, over)

    # 背景: 角丸の四角に上から下へのグラデーション
    pad, radius = (0, 13) if small else (2, 14)
    top, bottom = (42, 46, 57), (15, 17, 22)
    grad = Image.new("RGBA", (1, 256))
    for y in range(256):
        t = y / 255
        grad.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)) + (255,))
    grad = grad.resize((S, S), Image.BILINEAR)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box(pad, pad, 64 - pad, 64 - pad), radius=round(radius * k), fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)
    if detail:
        # 縁をうっすら明るくして立体感を出す
        layer(lambda d: d.rounded_rectangle(box(pad, pad, 64 - pad, 64 - pad), radius=round(radius * k),
                                            outline=(255, 255, 255, 26), width=round(0.6 * k)))

    if small:
        xs, tw, kw, kh, y0, y1 = (14, 32, 50), 6, 17, 11, 9, 55
    else:
        xs, tw, kw, kh, y0, y1 = (19, 32, 45), 4, 14, 8, 13, 51
    knobs_y = (38, 22, 31)

    # 溝と、つまみより下の光っている部分
    def tracks(d):
        for x, ky in zip(xs, knobs_y):
            d.rounded_rectangle(box(x - tw / 2, y0, x + tw / 2, y1), radius=round(tw / 2 * k), fill=(7, 8, 11, 255))
    layer(tracks)
    if lit:
        def lit_tracks(d):
            for x, ky in zip(xs, knobs_y):
                d.rounded_rectangle(box(x - tw / 2, ky, x + tw / 2, y1), radius=round(tw / 2 * k),
                                    fill=ICON_RED + (150 if small else 120,))
        layer(lit_tracks)

    # つまみの光 (ぼかした赤を下に敷く)
    if lit and detail:
        def glow(d):
            for x, ky in zip(xs, knobs_y):
                d.rounded_rectangle(box(x - kw / 2, ky - kh / 2, x + kw / 2, ky + kh / 2),
                                    radius=round(3 * k), fill=ICON_RED + (150,))
        layer(glow, blur=3)

    # つまみ: 本体、上半分のつや、白い指示線 (自作ツマミと同じ)
    def knobs(d):
        for x, ky in zip(xs, knobs_y):
            d.rounded_rectangle(box(x - kw / 2, ky - kh / 2, x + kw / 2, ky + kh / 2),
                                radius=round((2.5 if small else 3) * k), fill=knob + (255,))
    layer(knobs)
    if detail:
        def shine(d):
            for x, ky in zip(xs, knobs_y):
                d.rounded_rectangle(box(x - kw / 2 + 0.8, ky - kh / 2 + 0.6, x + kw / 2 - 0.8, ky - 0.6),
                                    radius=round(2.2 * k), fill=(255, 255, 255, 34))
        layer(shine)
        def mark(d):
            for x, ky in zip(xs, knobs_y):
                d.rectangle(box(x - kw / 2 + 2.5, ky - 0.45, x + kw / 2 - 2.5, ky + 0.45), fill=(255, 255, 255, 230))
        layer(mark)

    return img.resize((size, size), Image.LANCZOS)


def save_icon(path):
    """全サイズ入りの .ico を書く (exe・設定画面のファビコン用)"""
    imgs = [app_icon(s) for s in ICON_SIZES]
    imgs[-1].save(path, format="ICO", sizes=[(s, s) for s in ICON_SIZES], append_images=imgs[:-1])


_icon_cache = {}


def icon_bytes(path):
    """設定画面に返すアイコン (/favicon.ico は全サイズ入り、/icon.png は 256px)"""
    if path not in _icon_cache:
        import io
        buf = io.BytesIO()
        if path.endswith(".ico"):
            imgs = [app_icon(s) for s in (16, 24, 32, 48, 64)]
            imgs[-1].save(buf, format="ICO", sizes=[im.size for im in imgs], append_images=imgs[:-1])
        else:
            app_icon(256).save(buf, format="PNG")
        _icon_cache[path] = buf.getvalue()
    return _icon_cache[path]


def tray_image(lit=True):
    return app_icon(64, lit)
