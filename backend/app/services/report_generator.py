from datetime import datetime
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle


class ReportGenerator:
    @staticmethod
    def generate_excel(title: str, workbook_name: str, summary: dict, data: list[dict],
                       destination: Path) -> Path:
        wb = Workbook()
        ws = wb.active
        ws.title = "Report"
        ws.append([title])
        ws["A1"].font = Font(size=16, bold=True, color="FFFFFF")
        ws["A1"].fill = PatternFill("solid", fgColor="1F6F43")
        ws.append(["Workbook", workbook_name])
        ws.append(["Generated", datetime.now().strftime("%Y-%m-%d %H:%M")])
        ws.append([])
        for key, value in summary.items():
            ws.append([str(key), str(value)])
        ws.append([])
        if data:
            columns = list(data[0].keys())
            ws.append(columns)
            for row in data:
                ws.append([row.get(column, "") for column in columns])
        destination.parent.mkdir(parents=True, exist_ok=True)
        wb.save(destination)
        return destination

    @staticmethod
    def generate_pdf(title: str, workbook_name: str, summary: dict, data: list[dict],
                     destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        document = SimpleDocTemplate(str(destination), pagesize=A4)
        styles = getSampleStyleSheet()
        content = [
            Paragraph(title, styles["Title"]),
            Paragraph(f"Workbook: {workbook_name}", styles["Normal"]),
            Paragraph(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}", styles["Normal"]),
            Spacer(1, 12),
        ]
        table_data = [["Statistic", "Value"]] + [[str(key), str(value)] for key, value in summary.items()]
        table = Table(table_data, repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F6F43")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        content.append(table)
        if data:
            content.append(Spacer(1, 12))
            columns = list(data[0].keys())[:8]
            rows = [[" ".join(str(column).split()) for column in columns]]
            for item in data[:100]:
                rows.append([str(item.get(column, ""))[:80] for column in columns])
            data_table = Table(rows, repeatRows=1)
            data_table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E9F5EE")),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
            ]))
            content.append(data_table)
        document.build(content)
        return destination
