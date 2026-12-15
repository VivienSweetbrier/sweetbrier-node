from models.schemas import RealEstateOffer
from fpdf import FPDF


def _latin1_safe(text: str) -> str:
    """Sanitize text for core PDF Helvetica encoding without crashing on Unicode."""
    return str(text).encode("latin-1", "replace").decode("latin-1")


class ContractPDF(FPDF):
    def header(self):
        self.set_font("helvetica", "B", 15)
        self.cell(
            0,
            10,
            "OFFER TO PURCHASE REAL ESTATE",
            border=False,
            new_x="LMARGIN",
            new_y="NEXT",
            align="C",
        )
        self.ln(8)


def generate_offer_pdf_bytes(offer: RealEstateOffer) -> bytes:
    """Render a RealEstateOffer into downloadable PDF bytes."""
    pdf = ContractPDF()
    pdf.add_page()
    pdf.set_font("helvetica", size=12)

    buyers = ", ".join(offer.buyer_names) if offer.buyer_names else "TBD"
    price_str = (
        f"${offer.purchase_price:,.2f}"
        if offer.purchase_price and offer.purchase_price > 0
        else "Full List Price (TBD)"
    )

    pdf.multi_cell(0, 8, _latin1_safe(f"BUYER(S): {buyers}"), new_x="LMARGIN", new_y="NEXT")
    pdf.multi_cell(0, 8, _latin1_safe(f"PROPERTY ADDRESS: {offer.property_address}"), new_x="LMARGIN", new_y="NEXT")
    pdf.multi_cell(0, 8, _latin1_safe(f"PURCHASE PRICE: {price_str}"), new_x="LMARGIN", new_y="NEXT")
    pdf.multi_cell(0, 8, _latin1_safe(f"DEPOSIT AMOUNT: ${offer.deposit_amount:,.2f}"), new_x="LMARGIN", new_y="NEXT")
    pdf.multi_cell(0, 8, _latin1_safe(f"CLOSING DATE: {offer.closing_date}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(5)

    pdf.set_font("helvetica", "B", 12)
    pdf.cell(0, 8, "CONTINGENCIES:", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", size=12)

    if not offer.contingencies:
        pdf.cell(0, 8, "None", new_x="LMARGIN", new_y="NEXT")
    else:
        for cont in offer.contingencies:
            line = f"- {cont.type} ({cont.duration_days} days)"
            if cont.details:
                line += f" - {cont.details}"
            pdf.multi_cell(0, 8, _latin1_safe(line), new_x="LMARGIN", new_y="NEXT")

    if offer.special_clauses:
        pdf.ln(4)
        pdf.set_font("helvetica", "B", 12)
        pdf.cell(0, 8, "SPECIAL CLAUSES:", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("helvetica", size=12)
        for clause in offer.special_clauses:
            pdf.multi_cell(0, 8, _latin1_safe(f"- {clause}"), new_x="LMARGIN", new_y="NEXT")

    return bytes(pdf.output())


def generate_offer_pdf(offer: RealEstateOffer, output_path: str = "output_offer.pdf") -> str:
    """Write a RealEstateOffer PDF to disk and return the output path."""
    pdf_bytes = generate_offer_pdf_bytes(offer)
    with open(output_path, "wb") as f:
        f.write(pdf_bytes)
    return output_path
