"""Generate the synthetic supplier spec-sheet PDFs in this folder.

    uv run --with fpdf2 python data/supplier_docs/make_specs.py

Suppliers and product codes are fictional. The sheets mirror the shape of real
UK spec sheets (product, ingredients, the 14 regulated allergens, may-contain,
storage), and name the menu dishes each product goes into, which is the link
the recall responder (phase 7) follows from an alert to a dish.
"""

from pathlib import Path

from fpdf import FPDF

HERE = Path(__file__).parent

SPECS = [
    {
        "file": "hanok-gochujang.pdf",
        "supplier": "Hanok Pantry Ltd, Unit 4 Park Royal, London NW10",
        "product": "Gochujang Red Pepper Paste, 1 kg tub",
        "code": "HP-GOC-1K",
        "ingredients": "Rice syrup, red pepper powder (12%), wheat flour, fermented "
        "soybean powder, salt, rice, spirit vinegar.",
        "allergens": "Cereals containing gluten (wheat), Soya.",
        "may_contain": "Sesame.",
        "used_in": "Bibimbap, Spicy Pork Set, Spicy Pork Bowl, Sweet & Spicy Chicken, "
        "Tteokbokki, Kimchi Jjigae.",
        "storage": "Ambient until opened; refrigerate after opening, use within 3 months.",
    },
    {
        "file": "golden-mill-sesame-oil.pdf",
        "supplier": "Golden Mill Oils, Leicester LE4",
        "product": "Toasted Sesame Oil, 1 litre",
        "code": "GM-SES-1L",
        "ingredients": "100% toasted sesame seed oil.",
        "allergens": "Sesame.",
        "may_contain": "None declared.",
        "used_in": "Bibimbap, Bulgogi Bowl, Bulgogi Beef Set, Japchae, Gimbap, "
        "Sweet & Spicy Chicken.",
        "storage": "Store in a cool, dark place. Best before 18 months from production.",
    },
    {
        "file": "seoul-pantry-dangmyeon.pdf",
        "supplier": "Seoul Pantry Wholesale, Croydon CR0",
        "product": "Sweet Potato Glass Noodles (Dangmyeon), 1 kg",
        "code": "SP-DMY-1K",
        "ingredients": "Sweet potato starch (99%), water.",
        "allergens": "None of the 14 regulated allergens.",
        "may_contain": "Cereals containing gluten (wheat): made in a factory that "
        "also processes wheat noodles.",
        "used_in": "Japchae.",
        "storage": "Ambient, dry. Best before 24 months from production.",
    },
    {
        "file": "han-river-seafood-mix.pdf",
        "supplier": "Han River Seafood Ltd, Grimsby DN31",
        "product": "Frozen Seafood Mix (squid, prawn, mussel), 1 kg",
        "code": "HR-SEA-MIX",
        "ingredients": "Squid (40%), king prawn (Litopenaeus vannamei) (35%), "
        "mussel meat (25%), water glaze.",
        "allergens": "Crustaceans, Molluscs.",
        "may_contain": "Fish.",
        "used_in": "Haemul Pajeon, Sundubu Stew.",
        "storage": "Keep frozen at -18C or below. Do not refreeze once thawed.",
    },
    {
        "file": "dairyfields-condensed-milk.pdf",
        "supplier": "Dairyfields Foodservice, Taunton TA1",
        "product": "Sweetened Condensed Milk, 397 g can",
        "code": "DF-SCM-397",
        "ingredients": "Whole milk, sugar.",
        "allergens": "Milk.",
        "may_contain": "None declared.",
        "used_in": "Patbingsu.",
        "storage": "Ambient. Once opened, refrigerate and use within 5 days.",
    },
    {
        "file": "nutty-grains-hotteok-filling.pdf",
        "supplier": "Nutty Grains Co, Bradford BD1",
        "product": "Hotteok Sweet Filling Mix, 2 kg",
        "code": "NG-HOT-2K",
        "ingredients": "Brown sugar, chopped peanuts (12%), chopped walnuts (8%), "
        "cinnamon.",
        "allergens": "Peanuts, Nuts (walnut).",
        "may_contain": "Sesame, other tree nuts.",
        "used_in": "Hotteok.",
        "storage": "Ambient, dry. Best before 12 months from production.",
    },
    {
        "file": "hanok-soy-sauce.pdf",
        "supplier": "Hanok Pantry Ltd, Unit 4 Park Royal, London NW10",
        "product": "Naturally Brewed Soy Sauce, 1.8 litre",
        "code": "HP-SOY-18",
        "ingredients": "Water, soybeans (17%), wheat (15%), salt, alcohol.",
        "allergens": "Soya, Cereals containing gluten (wheat).",
        "may_contain": "None declared.",
        "used_in": "Bulgogi Beef Set, Bulgogi Bowl, Soy-Garlic Chicken Set, "
        "Soy Garlic Chicken, Japchae, Mandu, Tofu Bibim Set.",
        "storage": "Ambient. Refrigerate after opening.",
    },
]


def render(spec: dict) -> None:
    pdf = FPDF()
    pdf.set_title(spec["product"])
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 15)
    pdf.multi_cell(0, 8, "PRODUCT SPECIFICATION SHEET", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 11)
    pdf.ln(2)
    for label, key in [
        ("Supplier", "supplier"),
        ("Product", "product"),
        ("Product code", "code"),
        ("Ingredients", "ingredients"),
        ("Allergens (UK FIC, 14 regulated)", "allergens"),
        ("May contain", "may_contain"),
        ("Used in (Banchan dishes)", "used_in"),
        ("Storage and shelf life", "storage"),
    ]:
        pdf.set_font("Helvetica", "B", 11)
        pdf.multi_cell(0, 6, label, new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 11)
        pdf.multi_cell(0, 6, spec[key], new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
    pdf.output(str(HERE / spec["file"]))


if __name__ == "__main__":
    for spec in SPECS:
        render(spec)
        print("wrote", spec["file"])
