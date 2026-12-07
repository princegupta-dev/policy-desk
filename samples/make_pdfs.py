"""Regenerate the committed sample PDFs. Requires reportlab."""

from pathlib import Path
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parent
SAMPLES = {
    "northbridge": {
        "Scholarship_Policy.pdf": [
            "Northbridge College scholarship policy",
            "Scholarship rule: Merit Award | minimum year 2 | minimum GPA 8.5 | sports scholarship disallowed",
            "Scholarship rule: Access Award | minimum year 1 | minimum GPA 7.0 | sports scholarship allowed",
            "The Merit Award covers 60 percent of tuition.",
            "The Access Award covers 30 percent of tuition.",
        ],
        "Application_Guide.pdf": [
            "Northbridge College application guide",
            "The scholarship application deadline is 15 April.",
            "Submit the scholarship application through the student portal.",
            "Upload your transcript and proof of enrollment.",
            "The scholarship office issues decisions within 15 working days.",
            "The scholarship helpdesk is in Cedar Hall, room 204.",
        ],
    },
    "riverbend": {
        "Scholarship_Policy.pdf": [
            "Riverbend Institute scholarship policy",
            "Scholarship rule: Merit Award | minimum year 3 | minimum GPA 9.0 | sports scholarship allowed",
            "Scholarship rule: Access Award | minimum year 2 | minimum GPA 7.5 | sports scholarship disallowed",
            "The Merit Award covers 75 percent of tuition.",
            "The Access Award covers 40 percent of tuition.",
        ],
        "Application_Guide.pdf": [
            "Riverbend Institute application guide",
            "The scholarship application deadline is 30 May.",
            "Submit the scholarship application at the registrar counter.",
            "Bring a signed application and your transcript.",
            "The scholarship office issues decisions within 20 working days.",
            "The scholarship helpdesk is in Maple Building, room 12.",
        ],
    },
}

for tenant, files in SAMPLES.items():
    directory = ROOT / tenant
    directory.mkdir(exist_ok=True)
    for filename, lines in files.items():
        pdf = Canvas(str(directory / filename))
        pdf.setTitle(lines[0])
        y = 770
        for index, line in enumerate(lines):
            pdf.setFont("Helvetica-Bold" if index == 0 else "Helvetica", 16 if index == 0 else 10)
            pdf.drawString(40, y, line)
            y -= 36 if index == 0 else 27
        pdf.save()
