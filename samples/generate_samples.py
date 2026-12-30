"""Generate 3 synthetic e-Invoice PNG samples for demo & testing."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT_DIR = Path(__file__).parent


def _load_font(size: int):
    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def _draw_invoice(
    title: str,
    inv_no: str,
    issue_date: str,
    supplier_name: str,
    supplier_tin: str,
    gst_no: str,
    buyer_name: str,
    buyer_tin: str,
    currency: str,
    subtotal: str,
    tax_amount: str,
    total_amount: str,
) -> Image.Image:
    w, h = 900, 1120
    img = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(img)

    f_title = _load_font(34)
    f_h2 = _load_font(22)
    f_body = _load_font(20)

    # Header bar
    draw.rectangle([0, 0, w, 120], fill=(15, 23, 42))
    draw.text((50, 38), title, fill="white", font=f_title)
    draw.text((620, 48), inv_no, fill=(148, 163, 184), font=f_h2)

    y = 160
    draw.text((50, y), f"Issue Date: {issue_date}", fill=(30, 41, 59), font=f_body)
    draw.text((500, y), f"Currency: {currency}", fill=(30, 41, 59), font=f_body)

    y += 55
    draw.rectangle([50, y, 850, y + 145], outline=(203, 213, 225), width=2)
    draw.text((70, y + 15), "SUPPLIER", fill=(100, 116, 139), font=f_h2)
    draw.text((70, y + 50), supplier_name, fill=(15, 23, 42), font=f_h2)
    draw.text((70, y + 85), f"TIN: {supplier_tin}", fill=(30, 41, 59), font=f_body)
    draw.text((430, y + 85), f"GST/SST No.: {gst_no}", fill=(30, 41, 59), font=f_body)

    y += 175
    draw.rectangle([50, y, 850, y + 115], outline=(203, 213, 225), width=2)
    draw.text((70, y + 15), "BUYER", fill=(100, 116, 139), font=f_h2)
    draw.text((70, y + 50), buyer_name, fill=(15, 23, 42), font=f_h2)
    draw.text((70, y + 80), f"TIN: {buyer_tin}", fill=(30, 41, 59), font=f_body)

    # Line items table
    y += 155
    draw.rectangle([50, y, 850, y + 48], fill=(241, 245, 249))
    draw.text((70, y + 12), "Description", fill=(15, 23, 42), font=f_h2)
    draw.text((520, y + 12), "Qty", fill=(15, 23, 42), font=f_h2)
    draw.text((620, y + 12), "Unit", fill=(15, 23, 42), font=f_h2)
    draw.text((740, y + 12), "Amount", fill=(15, 23, 42), font=f_h2)

    y += 65
    draw.text((70, y), "Cloud ERP Subscription (Annual)", fill=(30, 41, 59), font=f_body)
    draw.text((525, y), "1", fill=(30, 41, 59), font=f_body)
    draw.text((620, y), "600.00", fill=(30, 41, 59), font=f_body)
    draw.text((740, y), "600.00", fill=(30, 41, 59), font=f_body)

    y += 45
    draw.text((70, y), "API Integration & Support Package", fill=(30, 41, 59), font=f_body)
    draw.text((525, y), "1", fill=(30, 41, 59), font=f_body)
    draw.text((620, y), "400.00", fill=(30, 41, 59), font=f_body)
    draw.text((740, y), "400.00", fill=(30, 41, 59), font=f_body)

    # Totals
    y += 95
    draw.line([50, y, 850, y], fill=(203, 213, 225), width=2)
    y += 25
    draw.text((560, y), "Subtotal:", fill=(30, 41, 59), font=f_h2)
    draw.text((730, y), subtotal, fill=(15, 23, 42), font=f_h2)
    y += 42
    draw.text((560, y), "Tax (6%):", fill=(30, 41, 59), font=f_h2)
    draw.text((730, y), tax_amount, fill=(15, 23, 42), font=f_h2)
    y += 50
    draw.rectangle([540, y - 8, 850, y + 42], fill=(241, 245, 249))
    draw.text((560, y), "TOTAL:", fill=(15, 23, 42), font=f_h2)
    draw.text((730, y), total_amount, fill=(15, 23, 42), font=f_h2)

    draw.text(
        (50, 1040),
        "Synthetic Demo Invoice for AgentArts e-Invoice Compliance Pipeline",
        fill=(148, 163, 184),
        font=_load_font(16),
    )
    return img


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Compliant invoice
    img_ok = _draw_invoice(
        title="TAX INVOICE",
        inv_no="INV-2026-0001",
        issue_date="2026-12-20",
        supplier_name="KL Cloud Systems Sdn Bhd",
        supplier_tin="C2584910200",
        gst_no="W10-1808-32000123",
        buyer_name="Penang Retail Holdings Bhd",
        buyer_tin="C9911223300",
        currency="MYR",
        subtotal="1000.00",
        tax_amount="60.00",
        total_amount="1060.00",
    )
    img_ok.save(OUT_DIR / "sample_compliant.png")

    # 2. Invalid math + missing GST
    img_bad = _draw_invoice(
        title="TAX INVOICE",
        inv_no="INV-2026-0002",
        issue_date="2026-12-21",
        supplier_name="Apex Digital Supplies Sdn Bhd",
        supplier_tin="C1122334455",
        gst_no="",
        buyer_name="Penang Retail Holdings Bhd",
        buyer_tin="C9911223300",
        currency="MYR",
        subtotal="1000.00",
        tax_amount="60.00",
        total_amount="1250.00",
    )
    img_bad.save(OUT_DIR / "sample_invalid_math_tax.png")

    # 3. Blurry / tilted low-confidence invoice
    img_blur = _draw_invoice(
        title="TAX INVOICE",
        inv_no="INV-2026-0003",
        issue_date="2026-12-22",
        supplier_name="Johor Logistics Pte Ltd",
        supplier_tin="C7766554433",
        gst_no="W10-1901-44009876",
        buyer_name="Penang Retail Holdings Bhd",
        buyer_tin="C9911223300",
        currency="MYR",
        subtotal="1000.00",
        tax_amount="60.00",
        total_amount="1060.00",
    )
    img_blur = img_blur.filter(ImageFilter.GaussianBlur(radius=3.5)).rotate(
        3.5, expand=True, fillcolor="white"
    )
    img_blur.save(OUT_DIR / "sample_blurry_low_conf.png")
    print(f"Generated 3 sample invoices in {OUT_DIR}")


if __name__ == "__main__":
    main()
