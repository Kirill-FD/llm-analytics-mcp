"""ReportingSkill — сборка итогового отчёта.

Собирает Markdown, самодостаточный HTML (картинки внутри файла в base64)
и, если установлен reportlab, PDF. Отсутствие reportlab не ломает работу —
отчёт просто выходит в двух форматах вместо трёх.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from analytics_mcp.core.models import PlotResult
from analytics_mcp.rendering.artifacts import report_path, save_report
from analytics_mcp.skills.base import Skill, skill_registry


class ReportingSkill(Skill):
    """Превращает графики, факты и текст LLM в готовый документ."""

    name = "ReportingSkill"
    description = (
        "Собирает Markdown / HTML / PDF-отчёт из графиков, evidence pack "
        "и текстовых выводов, подготовленных LLM."
    )

    def run(
        self,
        *,
        title: str,
        plots: list[PlotResult],
        evidence: dict[str, Any],
        narrative: str = "",
        recommendations: list[str] | None = None,
        cleaning_actions: list[str] | None = None,
        formats: tuple[str, ...] = ("md", "html", "pdf"),
    ) -> dict[str, Any]:
        """Собирает отчёт в запрошенных форматах.

        Args:
            title: Заголовок отчёта.
            plots: Построенные графики.
            evidence: Evidence pack от InsightGenerationSkill.
            narrative: Связный текст выводов, написанный LLM.
            recommendations: Практические рекомендации от LLM.
            cleaning_actions: Что было сделано при очистке — для раздела оговорок.
            formats: Какие форматы генерировать.

        Returns:
            Словарь со ссылками и путями по каждому сгенерированному формату.
        """
        generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        markdown = self._build_markdown(
            title, plots, evidence, narrative, recommendations or [],
            cleaning_actions or [], generated_at,
        )

        outputs: dict[str, Any] = {"generated_at": generated_at}

        if "md" in formats:
            url, path = save_report(markdown, title, ".md")
            outputs["markdown"] = {"url": url, "path": path}

        if "html" in formats:
            html = self._build_html(title, plots, markdown, generated_at)
            url, path = save_report(html, title, ".html")
            outputs["html"] = {"url": url, "path": path}

        if "pdf" in formats:
            pdf = self._build_pdf(title, plots, narrative, recommendations or [], generated_at)
            if pdf:
                outputs["pdf"] = pdf
            else:
                outputs["pdf_note"] = (
                    "PDF не сгенерирован: библиотека reportlab не установлена. "
                    "Markdown и HTML доступны."
                )

        return outputs

    # ------------------------------------------------------------------

    @staticmethod
    def _build_markdown(
        title: str,
        plots: list[PlotResult],
        evidence: dict[str, Any],
        narrative: str,
        recommendations: list[str],
        cleaning_actions: list[str],
        generated_at: str,
    ) -> str:
        """Собирает Markdown-версию отчёта."""
        lines: list[str] = [f"# {title}", "", f"*Сформирован: {generated_at}*", ""]

        shape = evidence.get("dataset_shape", {})
        if shape:
            lines += [
                f"Проанализировано **{shape.get('rows', 0):,} строк** "
                f"по **{shape.get('columns', 0)} колонкам**.".replace(",", " "),
                "",
            ]

        if narrative:
            lines += ["## Ключевые выводы", "", narrative.strip(), ""]

        totals = evidence.get("totals", {})
        if totals:
            lines += ["## Сводные показатели", "",
                      "| Показатель | Сумма | Среднее | Медиана |",
                      "|---|---:|---:|---:|"]
            for metric, values in totals.items():
                if isinstance(values, dict):
                    lines.append(
                        f"| {metric} | {values.get('sum', '—'):,} | "
                        f"{values.get('mean', '—'):,} | {values.get('median', '—'):,} |"
                    )
            if "profit_margin_pct" in totals:
                lines.append(f"| Рентабельность | {totals['profit_margin_pct']}% | — | — |")
            lines.append("")

        if plots:
            lines += ["## Визуализации", ""]
            for index, plot in enumerate(plots, start=1):
                lines += [
                    f"### {index}. {plot.title}", "",
                    f"![{plot.title}]({plot.url})", "",
                    "<details><summary>Числовая выжимка</summary>", "",
                    "```json",
                    json.dumps(plot.summary, ensure_ascii=False, indent=2),
                    "```", "", "</details>", "",
                ]

        if recommendations:
            lines += ["## Рекомендации", ""]
            lines += [f"{i}. {text}" for i, text in enumerate(recommendations, start=1)]
            lines.append("")

        if cleaning_actions:
            lines += ["## Как обрабатывались данные", ""]
            lines += [f"- {action}" for action in cleaning_actions]
            lines.append("")

        quality = evidence.get("data_quality", {})
        if quality:
            lines += [
                "## Ограничения",
                "",
                f"- Полнота данных после очистки: **{quality.get('completeness_pct', '—')}%**.",
            ]
            remaining = quality.get("remaining_missing") or {}
            if remaining:
                pairs = ", ".join(f"{k} ({v})" for k, v in remaining.items())
                lines.append(f"- Остались пропуски: {pairs}.")
            lines.append("")

        lines += ["---", "",
                  "*Отчёт собран автоматически: MCP-сервер `analytics_mcp` "
                  "выполнил расчёты и построил графики, LLM сформулировала выводы.*"]
        return "\n".join(lines)

    @staticmethod
    def _build_html(title: str, plots: list[PlotResult], markdown: str, generated_at: str) -> str:
        """Самодостаточный HTML: картинки вшиты, файл можно переслать одним куском."""
        blocks: list[str] = []
        for index, plot in enumerate(plots, start=1):
            summary = json.dumps(plot.summary, ensure_ascii=False, indent=2)
            blocks.append(
                f'<section><h3>{index}. {_escape(plot.title)}</h3>'
                f'<img src="data:image/png;base64,{plot.png_base64}" '
                f'alt="{_escape(plot.title)}"/>'
                f'<details><summary>Числовая выжимка</summary>'
                f'<pre>{_escape(summary)}</pre></details></section>'
            )

        body = _escape(markdown)
        return f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{_escape(title)}</title>
<style>
  :root {{ color-scheme: light; }}
  body {{ font-family: -apple-system, "Segoe UI", Roboto, sans-serif;
         max-width: 940px; margin: 0 auto; padding: 40px 24px;
         color: #22303C; line-height: 1.6; }}
  h1 {{ font-size: 30px; margin-bottom: 4px; }}
  h3 {{ margin-top: 32px; }}
  .meta {{ color: #6B7A88; font-size: 14px; margin-bottom: 32px; }}
  img {{ max-width: 100%; border: 1px solid #E3E8ED; border-radius: 10px; }}
  pre {{ background: #F6F8FA; padding: 14px; border-radius: 8px;
        overflow-x: auto; font-size: 12.5px; }}
  details {{ margin-top: 10px; }}
  summary {{ cursor: pointer; color: #2F6F8F; font-size: 14px; }}
  section {{ margin-bottom: 40px; }}
</style></head>
<body>
<h1>{_escape(title)}</h1>
<p class="meta">Сформирован: {generated_at}</p>
{"".join(blocks)}
<h2>Полный текст отчёта</h2>
<pre>{body}</pre>
</body></html>"""

    @staticmethod
    def _build_pdf(
        title: str,
        plots: list[PlotResult],
        narrative: str,
        recommendations: list[str],
        generated_at: str,
    ) -> dict[str, str] | None:
        """PDF через reportlab. Возвращает None, если библиотека недоступна."""
        try:
            from reportlab.lib.pagesizes import A4
            from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
            from reportlab.lib.units import cm
            from reportlab.pdfbase import pdfmetrics
            from reportlab.pdfbase.ttfonts import TTFont
            from reportlab.platypus import (
                Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer,
            )
        except ImportError:
            return None

        # Кириллица требует TTF-шрифта: встроенные Type1 её не содержат.
        font_name = "Helvetica"
        # Регистрируем обычное и жирное начертания парой: без явной привязки
        # через registerFontFamily тег <b> в разметке не даёт эффекта.
        for regular, bold in (
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
            ("/Library/Fonts/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf"),
        ):
            try:
                pdfmetrics.registerFont(TTFont("ReportFont", regular))
            except Exception:  # noqa: BLE001 — шрифта может не быть, это не ошибка
                continue
            try:
                pdfmetrics.registerFont(TTFont("ReportFont-Bold", bold))
                pdfmetrics.registerFontFamily(
                    "ReportFont", normal="ReportFont",
                    bold="ReportFont-Bold", italic="ReportFont",
                    boldItalic="ReportFont-Bold",
                )
            except Exception:  # noqa: BLE001 — жирного начертания может не быть
                pdfmetrics.registerFontFamily("ReportFont", normal="ReportFont")
            font_name = "ReportFont"
            break

        path = report_path(title, ".pdf")
        styles = getSampleStyleSheet()
        base = ParagraphStyle("Base", parent=styles["Normal"], fontName=font_name,
                              fontSize=10.5, leading=15.5)
        heading = ParagraphStyle("Heading", parent=base, fontSize=15, leading=20,
                                 spaceBefore=16, spaceAfter=8, textColor="#22303C")
        title_style = ParagraphStyle("Title", parent=base, fontSize=21, leading=26,
                                     spaceAfter=6)

        story: list[Any] = [
            Paragraph(_escape(title), title_style),
            Paragraph(f"Сформирован: {generated_at}", base),
            Spacer(1, 0.7 * cm),
        ]

        if narrative:
            story.append(Paragraph("Ключевые выводы", heading))
            story.extend(_markdown_to_flowables(narrative, base, heading, font_name))

        if recommendations:
            story.append(Paragraph("Рекомендации", heading))
            for index, text in enumerate(recommendations, start=1):
                story.append(Paragraph(f"{index}. {_escape(text)}", base))
                story.append(Spacer(1, 0.18 * cm))

        from reportlab.lib.utils import ImageReader

        for plot in plots:
            story.append(PageBreak())
            story.append(Paragraph(_escape(plot.title), heading))
            story.append(Spacer(1, 0.3 * cm))

            # reportlab не умеет выводить height=None: обе стороны нужно
            # посчитать явно, сохранив исходные пропорции картинки.
            source_width, source_height = ImageReader(plot.path).getSize()
            target_width = 16.5 * cm
            target_height = target_width * source_height / source_width
            max_height = 21 * cm
            if target_height > max_height:
                target_width *= max_height / target_height
                target_height = max_height

            story.append(Image(plot.path, width=target_width, height=target_height))

        SimpleDocTemplate(
            str(path), pagesize=A4,
            leftMargin=2 * cm, rightMargin=2 * cm,
            topMargin=1.8 * cm, bottomMargin=1.8 * cm,
            title=title,
        ).build(story)

        from analytics_mcp.config import public_url

        return {"url": public_url(f"reports/{path.name}"), "path": str(path)}


def _markdown_to_flowables(text: str, base_style, heading_style, font_name: str) -> list:
    """Преобразует Markdown из текста LLM в элементы PDF.

    Без этого заголовки выводились как «## Заголовок», а таблицы —
    строкой с вертикальными чертами. Полноценный markdown-парсер тут
    избыточен: модель использует ограниченный набор конструкций —
    заголовки, списки, жирный шрифт и простые таблицы.
    """
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    flowables: list = []
    table_buffer: list[list[str]] = []

    def flush_table() -> None:
        """Сбрасывает накопленные строки таблицы в PDF-таблицу."""
        if not table_buffer:
            return
        rows = [[Paragraph(_inline(cell), base_style) for cell in row]
                for row in table_buffer]
        table = Table(rows, hAlign="LEFT", repeatRows=1)
        table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D9DEE3")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F5F7")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        flowables.append(table)
        flowables.append(Spacer(1, 0.3 * cm))
        table_buffer.clear()

    sub_heading = ParagraphStyle(
        "SubHeading", parent=base_style, fontName=font_name,
        fontSize=12.5, leading=17, spaceBefore=12, spaceAfter=5,
    )

    for raw_line in text.strip().split("\n"):
        line = raw_line.strip()

        if not line:
            flush_table()
            continue

        # Строка таблицы
        if line.startswith("|") and line.endswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            # Разделитель вида |---|---| пропускаем
            if all(set(c) <= set("-: ") for c in cells):
                continue
            table_buffer.append(cells)
            continue

        flush_table()

        if line.startswith("### "):
            flowables.append(Paragraph(_inline(line[4:]), sub_heading))
        elif line.startswith("## "):
            flowables.append(Paragraph(_inline(line[3:]), heading_style))
        elif line.startswith("# "):
            flowables.append(Paragraph(_inline(line[2:]), heading_style))
        elif line.startswith(("- ", "* ")):
            flowables.append(Paragraph(f"• {_inline(line[2:])}", base_style))
            flowables.append(Spacer(1, 0.12 * cm))
        else:
            flowables.append(Paragraph(_inline(line), base_style))
            flowables.append(Spacer(1, 0.18 * cm))

    flush_table()
    return flowables


def _inline(text: str) -> str:
    """Переводит **жирный**, *курсив* и `код` в разметку reportlab.

    Код выделяется жирным, а не моноширинным шрифтом: reportlab не умеет
    подбирать семейство Courier, когда основной шрифт зарегистрирован
    как отдельный TTF, и падает с ошибкой маппинга.
    """
    import re

    escaped = _escape(text)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", escaped)
    escaped = re.sub(r"`([^`]+?)`", r"<b>\1</b>", escaped)
    return escaped


def _escape(text: str) -> str:
    """Минимальное HTML/XML-экранирование."""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


reporting_skill = skill_registry.register(ReportingSkill())
