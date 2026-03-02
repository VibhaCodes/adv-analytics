from django.shortcuts import render
from django.http import HttpResponse
import pandas as pd
import os

from io import BytesIO
import base64

# Plot libs
import matplotlib
matplotlib.use("Agg")  # required for server environment (no GUI)
import matplotlib.pyplot as plt
import seaborn as sns

# PDF
from reportlab.pdfgen import canvas


def home(request):
    return render(request, "index.html")


def _build_numeric_statements(df: pd.DataFrame, col: str):
    s = pd.to_numeric(df[col], errors="coerce").dropna()
    if s.empty:
        return [f"'{col}' has no numeric data."]

    q1 = s.quantile(0.25)
    q2 = s.quantile(0.50)
    q3 = s.quantile(0.75)

    iqr = q3 - q1
    lb = q1 - 1.5 * iqr
    ub = q3 + 1.5 * iqr
    outliers = s[(s < lb) | (s > ub)].shape[0]

    return [
        f"'{col}' has total numeric records {len(s)}.",
        f"Average (mean) of '{col}' is {s.mean():.2f}.",
        f"Minimum value of '{col}' is {s.min():.2f}.",
        f"Maximum value of '{col}' is {s.max():.2f}.",
        f"50% (median) of '{col}' is {q2:.2f}.",
        f"25% (Q1) is {q1:.2f} and 75% (Q3) is {q3:.2f}.",
        f"IQR outliers count for '{col}' is {outliers} (LB={lb:.2f}, UB={ub:.2f}).",
    ]


def _build_object_statements(df: pd.DataFrame, col: str):
    s = df[col].astype("string")
    total = s.shape[0]
    non_null = s.notna().sum()
    unique = s.nunique(dropna=True)

    top = s.value_counts(dropna=True).head(1)
    if len(top) == 0:
        return [f"'{col}' has no non-null values."]

    top_val = str(top.index[0])
    top_count = int(top.iloc[0])
    top_pct = (top_count / non_null) * 100 if non_null else 0

    # 4 statements for object column (as you wanted 3-4)
    return [
        f"'{col}' has total records {total}.",
        f"Non-null values in '{col}' are {non_null}.",
        f"Unique values in '{col}' are {unique}.",
        f"Most frequent value is '{top_val}' with {top_count} records ({top_pct:.2f}% of non-null).",
    ]


def _plot_to_base64():
    """Convert current matplotlib plot to base64 png for HTML."""
    buffer = BytesIO()
    plt.savefig(buffer, format="png", bbox_inches="tight")
    buffer.seek(0)
    img_png = buffer.getvalue()
    buffer.close()
    plt.close()
    return base64.b64encode(img_png).decode("utf-8")


def analyze(request):
    if request.method != "POST" or "file" not in request.FILES:
        return render(request, "index.html", {"error": "Please upload a CSV or Excel file."})

    f = request.FILES["file"]
    ext = os.path.splitext(f.name)[1].lower()

    try:
        if ext == ".csv":
            df = pd.read_csv(f)
        elif ext in [".xlsx", ".xls"]:
            df = pd.read_excel(f)
        else:
            return render(request, "index.html", {"error": "Only CSV or Excel files are allowed."})
    except Exception as e:
        return render(request, "index.html", {"error": f"File read error: {e}"})

    # -----------------------
    # 1) Descriptive Table
    # -----------------------
    desc_table = df.describe(include="all").reset_index()
    desc_table.rename(columns={"index": "metric"}, inplace=True)

    # Convert NaN to "" for clean display
    desc_table = desc_table.fillna("")

    # HTML table for UI
    desc_table_html = desc_table.to_html(classes="table table-striped table-bordered", index=False)

    # -----------------------
    # 2) Statements (as before)
    # -----------------------
    analysis = []
    analysis.append({
        "title": "Dataset Summary",
        "lines": [
            f"Rows: {df.shape[0]}",
            f"Columns: {df.shape[1]}",
            f"Column names: {', '.join(df.columns.astype(str).tolist())}",
        ],
    })

    numeric_cols = df.select_dtypes(include=["number"]).columns.tolist()
    object_cols = [c for c in df.columns if c not in numeric_cols]

    for col in numeric_cols:
        analysis.append({"title": f"Numeric Column: {col}", "lines": _build_numeric_statements(df, col)})

    for col in object_cols:
        analysis.append({"title": f"Object Column: {col}", "lines": _build_object_statements(df, col)})

    # Store for downloads
    request.session["report_analysis"] = analysis
    request.session["report_filename_base"] = os.path.splitext(f.name)[0] + "_analysis"

    # -----------------------
    # 3) Graphs (Heatmap, Histogram, Boxplot, Scatter)
    # -----------------------
    graphs = []

    if len(numeric_cols) > 0:
        # Heatmap
        plt.figure(figsize=(8, 5))
        sns.heatmap(df[numeric_cols].corr(), annot=True)
        graphs.append({"title": "Correlation Heatmap", "img": _plot_to_base64()})

        # Histogram (all numeric)
        df[numeric_cols].hist(figsize=(10, 6))
        graphs.append({"title": "Histograms (Numeric Columns)", "img": _plot_to_base64()})

        # Boxplot
        plt.figure(figsize=(10, 5))
        sns.boxplot(data=df[numeric_cols])
        plt.xticks(rotation=45)
        graphs.append({"title": "Boxplot (Numeric Columns)", "img": _plot_to_base64()})

        # Scatter (first two numeric columns)
        if len(numeric_cols) >= 2:
            x = numeric_cols[0]
            y = numeric_cols[1]
            plt.figure(figsize=(7, 5))
            plt.scatter(df[x], df[y])
            plt.xlabel(x)
            plt.ylabel(y)
            graphs.append({"title": f"Scatter Plot ({x} vs {y})", "img": _plot_to_base64()})

    # Save desc_table for downloads (CSV/Excel)
    request.session["desc_table"] = desc_table.to_dict(orient="records")

    return render(
        request,
        "results.html",
        {
            "analysis": analysis,
            "desc_table_html": desc_table_html,
            "graphs": graphs,
        },
    )


def _analysis_to_dataframe(analysis):
    rows = []
    for block in analysis:
        title = block["title"]
        for line in block["lines"]:
            rows.append({"Section": title, "Statement": line})
    return pd.DataFrame(rows)


def download_csv(request):
    analysis = request.session.get("report_analysis")
    base = request.session.get("report_filename_base", "analysis_report")
    if not analysis:
        return HttpResponse("No report found. Please analyze a file first.", status=400)

    out_df = _analysis_to_dataframe(analysis)

    buffer = BytesIO()
    out_df.to_csv(buffer, index=False)
    buffer.seek(0)

    resp = HttpResponse(buffer.getvalue(), content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="{base}.csv"'
    return resp


def download_excel(request):
    analysis = request.session.get("report_analysis")
    base = request.session.get("report_filename_base", "analysis_report")
    desc_rows = request.session.get("desc_table", [])

    if not analysis:
        return HttpResponse("No report found. Please analyze a file first.", status=400)

    out_df = _analysis_to_dataframe(analysis)
    desc_df = pd.DataFrame(desc_rows)

    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        desc_df.to_excel(writer, index=False, sheet_name="Descriptive_Table")
        out_df.to_excel(writer, index=False, sheet_name="Statements")

    output.seek(0)
    resp = HttpResponse(
        output.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    resp["Content-Disposition"] = f'attachment; filename="{base}.xlsx"'
    return resp


def download_pdf(request):
    analysis = request.session.get("report_analysis")
    base = request.session.get("report_filename_base", "analysis_report")

    if not analysis:
        return HttpResponse("No report found. Please analyze a file first.", status=400)

    resp = HttpResponse(content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{base}.pdf"'

    p = canvas.Canvas(resp)
    y = 800

    p.setFont("Helvetica-Bold", 14)
    p.drawString(80, y, "Descriptive Analytics Report")
    y -= 30

    p.setFont("Helvetica", 10)

    for block in analysis:
        # section title
        if y < 80:
            p.showPage()
            y = 800
            p.setFont("Helvetica", 10)

        p.setFont("Helvetica-Bold", 11)
        p.drawString(80, y, block["title"])
        y -= 18
        p.setFont("Helvetica", 10)

        for line in block["lines"]:
            if y < 60:
                p.showPage()
                y = 800
                p.setFont("Helvetica", 10)

            # Keep line short in PDF
            safe_line = line[:110]
            p.drawString(90, y, safe_line)
            y -= 14

        y -= 8

    p.save()
    return resp