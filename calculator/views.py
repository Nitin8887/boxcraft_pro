import json
import uuid
import datetime
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_POST
from django.db.models import Count, Sum
from django.contrib.auth.forms import SetPasswordForm
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.conf import settings

from .models import User, Quotation, PaperRate, CostSettings, PasswordResetToken
from .forms import LoginForm, RegisterForm, ProfileForm
from .calculations import calc_sheet, calc_costs, get_default_layers, LAYER_NAMES


def home(request):
    return render(request, "calculator/home.html")


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    if request.method == "POST":
        form = LoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            if not user.is_approved:
                messages.error(request, "Your account is pending admin approval. You'll receive an email once activated.")
            elif user.is_disabled:
                messages.error(request, "Your account has been disabled. Contact admin.")
            else:
                login(request, user)
                return redirect("dashboard")
        else:
            messages.error(request, "Invalid username or password.")
    else:
        form = LoginForm(request)
    return render(request, "calculator/login.html", {"form": form})


def logout_view(request):
    logout(request)
    return redirect("login")


def register_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    if request.method == "POST":
        form = RegisterForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False)
            user.is_approved = False
            user.save()
            # Notify admin by email
            domain = request.get_host()
            protocol = "https" if request.is_secure() else "http"
            admin_url = f"{protocol}://{domain}/admin-panel/"
            body = render_to_string("calculator/email/admin_new_user.txt", {
                "user": user,
                "admin_url": admin_url,
                "domain": domain,
            })
            try:
                send_mail(
                    "BoxCraft Pro — New User Registration Awaiting Approval",
                    body,
                    settings.DEFAULT_FROM_EMAIL,
                    [settings.EMAIL_HOST_USER],
                    fail_silently=True,
                )
            except Exception:
                pass
            return render(request, "calculator/pending_approval.html", {"email": user.email})
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f"{error}")
    else:
        form = RegisterForm()
    return render(request, "calculator/register.html", {"form": form})


@login_required
def dashboard(request):
    user = request.user
    query = request.GET.get("q", "")
    if user.is_admin:
        qs = Quotation.objects.select_related("user").all()
    else:
        qs = Quotation.objects.filter(user=user)
    if query:
        qs = qs.filter(quotation_number__icontains=query) | qs.filter(box_name__icontains=query) | qs.filter(customer_name__icontains=query)
    quotations = qs[:50]
    total = qs.count()
    return render(request, "calculator/dashboard.html", {
        "quotations": quotations,
        "total": total,
        "query": query,
    })


@login_required
def estimator(request):
    ply_count = int(request.session.get("est_ply_count", 5))
    dims = request.session.get("est_dims", {
        "boxName": "New Box", "length": 250, "width": 290, "height": 250,
        "plyCount": ply_count, "numberOfUps": 1, "quantity": 1,
    })
    layers = request.session.get("est_layers", get_default_layers(ply_count))
    cs = CostSettings.get_settings()
    cost_inputs = request.session.get("est_cost_inputs", {
        "wastePercent": cs.waste_percent,
        "conversionCostPerKg": cs.conversion_cost_per_kg,
        "overheadCharges": cs.overhead_charges,
        "profitPercent": cs.profit_percent,
        "taxPercent": cs.tax_percent,
    })
    sheet = calc_sheet(dims)
    costs = calc_costs(layers, sheet, cost_inputs)
    step = int(request.GET.get("step", 1))

    cost_summary = [
        ("Total GSM", f"{costs['totalGSM']:.0f}"),
        ("Total BS", f"{costs['totalBS']:.2f}"),
        ("Total Weight", f"{costs['totalWeightGm']:.0f} gm"),
        ("Net Paper Cost", f"₹{costs['netPaperCost']:.2f}"),
    ]
    cost_fields = [
        ("wastePercent", "Waste %", cost_inputs["wastePercent"], "%"),
        ("conversionCostPerKg", "Conversion Cost / kg", cost_inputs["conversionCostPerKg"], "₹"),
        ("overheadCharges", "Overhead Charges", cost_inputs["overheadCharges"], "₹"),
        ("profitPercent", "Profit %", cost_inputs["profitPercent"], "%"),
        ("taxPercent", "Tax %", cost_inputs["taxPercent"], "%"),
    ]
    cost_rows = [
        {"label": "Net Paper Cost", "val": f"₹{costs['netPaperCost']:.2f}", "bold": False},
        {"label": f"Waste Cost ({cost_inputs['wastePercent']}%)", "val": f"₹{costs['wasteCost']:.2f}", "bold": False},
        {"label": "Gross Paper Cost", "val": f"₹{costs['grossPaperCost']:.2f}", "bold": True},
        {"label": "Conversion Cost", "val": f"₹{costs['conversionCost']:.2f}", "bold": False},
        {"label": "Overhead Charges", "val": f"₹{cost_inputs['overheadCharges']:.2f}", "bold": False},
        {"label": "Box MFG Cost", "val": f"₹{costs['boxMfgCost']:.2f}", "bold": True},
        {"label": "Box Price (before tax)", "val": f"₹{costs['boxPrice']:.2f}", "bold": True},
        {"label": f"Tax ({cost_inputs['taxPercent']}%)", "val": f"₹{costs['boxPriceWithTax'] - costs['boxPrice']:.2f}", "bold": False},
    ]
    dims_fields = [
        ("length", "Length"),
        ("width", "Width"),
        ("height", "Height"),
    ]
    return render(request, "calculator/estimator.html", {
        "step": step,
        "dims": dims,
        "layers": layers,
        "cost_inputs": cost_inputs,
        "sheet": sheet,
        "costs": costs,
        "ply_options": [3, 5, 7],
        "cost_summary": cost_summary,
        "cost_fields": cost_fields,
        "cost_rows": cost_rows,
        "dims_fields": dims_fields,
    })


@login_required
def estimator_calculate(request):
    if request.method != "POST":
        return redirect("estimator")

    action = request.POST.get("action", "")
    step = int(request.POST.get("step", 1))

    # Load existing session data
    dims = request.session.get("est_dims", {
        "boxName": "New Box", "length": 250, "width": 290, "height": 250,
        "plyCount": 5, "numberOfUps": 1,
    })
    layers = request.session.get("est_layers", get_default_layers(5))
    _cs = CostSettings.get_settings()
    cost_inputs = request.session.get("est_cost_inputs", {
        "wastePercent": _cs.waste_percent,
        "conversionCostPerKg": _cs.conversion_cost_per_kg,
        "overheadCharges": _cs.overhead_charges,
        "profitPercent": _cs.profit_percent,
        "taxPercent": _cs.tax_percent,
    })

    # Update from POST depending on step
    if step == 1:
        dims["boxName"] = request.POST.get("boxName", dims["boxName"])
        dims["length"] = float(request.POST.get("length", dims["length"]))
        dims["width"] = float(request.POST.get("width", dims["width"]))
        dims["height"] = float(request.POST.get("height", dims["height"]))
        new_ply = int(request.POST.get("plyCount", dims["plyCount"]))
        if new_ply != dims["plyCount"]:
            dims["plyCount"] = new_ply
            layers = get_default_layers(new_ply)
        dims["numberOfUps"] = int(request.POST.get("numberOfUps", dims["numberOfUps"]))
        dims["quantity"] = int(request.POST.get("quantity", dims.get("quantity", 1)))
        request.session["est_dims"] = dims
        request.session["est_layers"] = layers
    elif step == 2:
        new_layers = []
        for i, layer in enumerate(layers):
            new_layer = {
                "name": layer["name"],
                "isFlute": layer["isFlute"],
                "bf": float(request.POST.get(f"bf_{i}", layer["bf"])),
                "gsm": float(request.POST.get(f"gsm_{i}", layer["gsm"])),
                "ratePerKg": float(request.POST.get(f"ratePerKg_{i}", layer["ratePerKg"])),
                "ff": float(request.POST.get(f"ff_{i}", layer.get("ff", 1.4))),
            }
            new_layers.append(new_layer)
        layers = new_layers
        request.session["est_layers"] = layers
    elif step == 3:
        cost_inputs["wastePercent"] = float(request.POST.get("wastePercent", cost_inputs["wastePercent"]))
        cost_inputs["conversionCostPerKg"] = float(request.POST.get("conversionCostPerKg", cost_inputs["conversionCostPerKg"]))
        cost_inputs["overheadCharges"] = float(request.POST.get("overheadCharges", cost_inputs["overheadCharges"]))
        cost_inputs["profitPercent"] = float(request.POST.get("profitPercent", cost_inputs["profitPercent"]))
        cost_inputs["taxPercent"] = float(request.POST.get("taxPercent", cost_inputs["taxPercent"]))
        request.session["est_cost_inputs"] = cost_inputs

    sheet = calc_sheet(dims)
    costs = calc_costs(layers, sheet, cost_inputs)

    if action == "save" or action == "generate":
        now = datetime.datetime.now()
        quotation_number = f"QT-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        q = Quotation(
            user=request.user,
            quotation_number=quotation_number,
            box_name=dims["boxName"],
            length=dims["length"],
            width=dims["width"],
            height=dims["height"],
            ply_count=dims["plyCount"],
            number_of_ups=dims["numberOfUps"],
            quantity=int(dims.get("quantity", 1)),
            customer_name="",
            customer_company="",
            customer_address="",
            customer_phone="",
            customer_email="",
        )
        q.layers = layers
        q.cost_inputs = cost_inputs
        q.sheet_calc = sheet
        q.cost_calc = costs
        q.save()
        # Clear estimator session
        for k in ["est_dims", "est_layers", "est_cost_inputs", "est_ply_count"]:
            request.session.pop(k, None)
        if action == "generate":
            return redirect("quotation_detail", pk=q.pk)
        messages.success(request, f"Quotation {quotation_number} saved successfully!")
        return redirect("dashboard")

    next_step = step + 1 if action == "next" else max(1, step - 1)
    return redirect(f"/estimator/?step={next_step}")


@login_required
def quotation_view(request):
    latest = Quotation.objects.filter(user=request.user).first()
    if latest:
        return redirect("quotation_detail", pk=latest.pk)
    return redirect("estimator")


@login_required
def quotation_detail(request, pk):
    q = get_object_or_404(Quotation, pk=pk)
    if not request.user.is_admin and q.user != request.user:
        return redirect("dashboard")
    sc = q.sheet_calc
    cc = q.cost_calc
    ci = q.cost_inputs
    spec_items = [
        ("Box Name", q.box_name),
        ("Ply Count", f"{q.ply_count} Ply"),
        ("Dimensions", f"{q.length}×{q.width}×{q.height} mm"),
        ("Number of Ups", str(q.number_of_ups)),
        ("Cutting Length", f"{sc.get('cuttingLengthMm')} mm"),
        ("Decal Size", f"{sc.get('decalSizeMm')} mm"),
        ("Sheet Area", f"{sc.get('areaSqM', 0):.4f} m²"),
        ("Total GSM", f"{cc.get('totalGSM', 0):.0f}"),
    ]
    admin_cost_rows = [
        {"label": "Net Paper Cost",                              "val": f"₹{cc.get('netPaperCost', 0):.2f}",                                       "bold": False},
        {"label": f"Waste Cost ({ci.get('wastePercent', 3)}%)", "val": f"₹{cc.get('wasteCost', 0):.2f}",                                           "bold": False},
        {"label": "Gross Paper Cost",                            "val": f"₹{cc.get('grossPaperCost', 0):.2f}",                                      "bold": True},
        {"label": "Conversion Cost",                             "val": f"₹{cc.get('conversionCost', 0):.2f}",                                      "bold": False},
        {"label": "Overhead Charges",                            "val": f"₹{float(ci.get('overheadCharges', 0)):.2f}",                              "bold": False},
        {"label": "Box MFG Cost",                                "val": f"₹{cc.get('boxMfgCost', 0):.2f}",                                          "bold": True},
        {"label": f"Profit ({ci.get('profitPercent', 15)}%)",   "val": f"₹{(cc.get('boxPrice', 0) - cc.get('boxMfgCost', 0)):.2f}",                "bold": False},
    ]
    single_price      = cc.get('boxPriceWithTax', 0)
    qty               = q.quantity if q.quantity > 0 else 1
    total_price       = single_price * qty
    profit_amount     = cc.get('boxPrice', 0) - cc.get('boxMfgCost', 0)
    tax_amount        = cc.get('boxPriceWithTax', 0) - cc.get('boxPrice', 0)
    net_paper_cost    = cc.get('netPaperCost', 0)
    conversion_cost   = cc.get('conversionCost', 0)
    overhead_charges  = float(ci.get('overheadCharges', 0))
    profit_percent    = ci.get('profitPercent', 15)
    tax_percent       = ci.get('taxPercent', 0)
    sheet_weight_gm   = cc.get('totalWeightGm', 0)
    sheet_size        = f"{sc.get('cuttingLengthMm', '—')}×{sc.get('decalSizeMm', '—')}"

    cost_rows = [
        {"label": "Box Price (before tax)", "val": f"₹{cc.get('boxPrice', 0):.2f}", "bold": True},
        {"label": f"Tax ({ci.get('taxPercent', 0)}%)", "val": f"₹{tax_amount:.2f}", "bold": False},
    ]
    return render(request, "calculator/quotation.html", {
        "q": q,
        "spec_items": spec_items,
        "cost_rows": cost_rows,
        "admin_cost_rows": admin_cost_rows,
        "is_admin": request.user.is_admin,
        "single_price": single_price,
        "total_price": total_price,
        "qty": qty,
        "profit_amount": profit_amount,
        "tax_amount": tax_amount,
        "net_paper_cost": net_paper_cost,
        "conversion_cost": conversion_cost,
        "overhead_charges": overhead_charges,
        "profit_percent": profit_percent,
        "tax_percent": tax_percent,
        "sheet_weight_gm": sheet_weight_gm,
        "sheet_size": sheet_size,
    })


@login_required
@require_POST
def update_customer(request, pk):
    q = get_object_or_404(Quotation, pk=pk)
    if not request.user.is_admin and q.user != request.user:
        return redirect("dashboard")
    q.customer_name = request.POST.get("customer_name", "")
    q.customer_company = request.POST.get("customer_company", "")
    q.customer_address = request.POST.get("customer_address", "")
    q.customer_phone = request.POST.get("customer_phone", "")
    q.customer_email = request.POST.get("customer_email", "")
    q.save()
    messages.success(request, "Customer details updated.")
    return redirect("quotation_detail", pk=pk)


@login_required
def download_pdf(request, pk):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        SimpleDocTemplate, Table, TableStyle,
        Spacer, Flowable, KeepTogether,
    )
    from reportlab.lib.utils import ImageReader
    import io, qrcode

    q = get_object_or_404(Quotation, pk=pk)
    if not request.user.is_admin and q.user != request.user:
        return redirect("dashboard")

    # ── Color palette ─────────────────────────────────────────────
    C_HEADER_BG  = colors.HexColor("#0f0804")
    C_PRIMARY    = colors.HexColor("#f97316")
    C_PRIMARY_DK = colors.HexColor("#ea580c")
    C_ACCENT     = colors.HexColor("#fb923c")
    C_LIGHT_BG   = colors.HexColor("#fff7f0")
    C_BORDER     = colors.HexColor("#fed7aa")
    C_LABEL      = colors.HexColor("#9a6a50")
    C_TEXT       = colors.HexColor("#1a1a1a")
    C_WHITE      = colors.white
    C_MUTED      = colors.HexColor("#c2a090")
    C_TABLE_HDR  = colors.HexColor("#1a0c06")
    C_ROW_ALT    = colors.HexColor("#fdf9f6")

    PAGE_W, PAGE_H = A4
    MARGIN    = 14 * mm
    HEADER_H  = 30 * mm
    FOOTER_H  = 22 * mm
    CONTENT_W = PAGE_W - 2 * MARGIN

    sc          = q.sheet_calc
    cc          = q.cost_calc
    ci          = q.cost_inputs
    is_admin    = request.user.is_admin
    prepared_by = q.user.get_full_name() or q.user.username

    # ── Rounded-rect path helper (works with any canvas instance) ──
    def rr_path(cv, x, y, w, h, r):
        p = cv.beginPath()
        p.moveTo(x + r, y)
        p.lineTo(x + w - r, y)
        p.arcTo(x + w - 2*r, y,         x + w,    y + 2*r, startAng=-90, extent=90)
        p.lineTo(x + w, y + h - r)
        p.arcTo(x + w - 2*r, y + h - 2*r, x + w, y + h,   startAng=0,   extent=90)
        p.lineTo(x + r, y + h)
        p.arcTo(x,       y + h - 2*r,   x + 2*r, y + h,   startAng=90,  extent=90)
        p.lineTo(x, y + r)
        p.arcTo(x, y, x + 2*r, y + 2*r,                   startAng=180, extent=90)
        p.close()
        return p

    # ── Per-page header + footer callback ─────────────────────────
    def draw_page(cv, doc):
        cv.saveState()

        # ---------- HEADER ----------
        cv.setFillColor(C_HEADER_BG)
        cv.rect(0, PAGE_H - HEADER_H, PAGE_W, HEADER_H, fill=1, stroke=0)
        cv.setFillColor(C_PRIMARY)
        cv.rect(0, PAGE_H - HEADER_H, PAGE_W, 1.2, fill=1, stroke=0)

        icon_x = MARGIN
        icon_y = PAGE_H - HEADER_H + 7*mm
        icon_sz = 13 * mm
        p_icon = rr_path(cv, icon_x, icon_y, icon_sz, icon_sz, 2*mm)
        cv.setFillColor(C_PRIMARY)
        cv.drawPath(p_icon, fill=1, stroke=0)
        cv.setFillColor(C_WHITE)
        cv.setFont("Helvetica-Bold", 16)
        cv.drawCentredString(icon_x + icon_sz / 2, icon_y + 3.5*mm, "B")

        tx = icon_x + icon_sz + 3*mm
        cv.setFont("Helvetica-Bold", 16)
        cv.setFillColor(C_WHITE)
        cv.drawString(tx, PAGE_H - HEADER_H + 15*mm, "BoxCraft ")
        cv.setFillColor(C_ACCENT)
        nw = cv.stringWidth("BoxCraft ", "Helvetica-Bold", 16)
        cv.drawString(tx + nw, PAGE_H - HEADER_H + 15*mm, "Pro")
        cv.setFont("Helvetica", 6.5)
        cv.setFillColor(C_MUTED)
        cv.drawString(tx, PAGE_H - HEADER_H + 9*mm, "Smart Packaging, Stronger Tomorrow")

        # ---------- FOOTER ----------
        fy = MARGIN / 2
        fh = FOOTER_H - 4*mm
        cv.setFillColor(colors.HexColor("#f8f4f1"))
        cv.rect(MARGIN, fy, CONTENT_W, fh, fill=1, stroke=0)
        cv.setStrokeColor(C_BORDER)
        cv.setLineWidth(0.5)
        cv.line(MARGIN, fy + fh, MARGIN + CONTENT_W, fy + fh)

        try:
            qr = qrcode.QRCode(version=1, box_size=3, border=1)
            qr.add_data(q.quotation_number)
            qr.make(fit=True)
            qr_img = qr.make_image(fill_color="#0f0804", back_color="white")
            qr_buf = io.BytesIO()
            qr_img.save(qr_buf, format="PNG")
            qr_buf.seek(0)
            qr_sz = 14*mm
            cv.drawImage(ImageReader(qr_buf),
                         MARGIN + CONTENT_W - qr_sz - 2*mm, fy + 1*mm,
                         width=qr_sz, height=qr_sz)
        except Exception:
            pass

        fy_top  = fy + fh - 5*mm
        col1_x  = MARGIN + 3*mm
        col2_x  = MARGIN + 70*mm
        col3_x  = MARGIN + 120*mm
        cv.setFillColor(C_TEXT)
        cv.setFont("Helvetica-Bold", 7.5)
        cv.drawString(col1_x, fy_top, "BoxCraft Pro Pvt. Ltd.")
        cv.setFont("Helvetica", 6.5)
        cv.setFillColor(C_LABEL)
        cv.drawString(col1_x, fy_top - 5*mm, "123 Packaging Street, Industrial Area,")
        cv.drawString(col1_x, fy_top - 9*mm, "Mumbai, Maharashtra - 400001, India")
        cv.setFillColor(C_PRIMARY)
        cv.drawString(col2_x, fy_top, "\u260e")
        cv.setFillColor(C_LABEL)
        cv.drawString(col2_x + 5*mm, fy_top, "+91 98765 43210")
        cv.setFillColor(C_PRIMARY)
        cv.drawString(col2_x, fy_top - 5*mm, "\u2709")
        cv.setFillColor(C_LABEL)
        cv.drawString(col2_x + 5*mm, fy_top - 5*mm, "info@boxcraftpro.com")
        cv.setFillColor(C_PRIMARY)
        cv.drawString(col3_x, fy_top, "\u26ac")
        cv.setFillColor(C_LABEL)
        cv.drawString(col3_x + 5*mm, fy_top, "www.boxcraftpro.com")

        cv.restoreState()

    # ── Custom Flowables ──────────────────────────────────────────

    class RoundedTable(Flowable):
        """Table clipped to rounded corners with a border overlay."""
        def __init__(self, table, width, r=2*mm, border_color=None, border_w=0.7):
            Flowable.__init__(self)
            self._table = table
            self._avail = width
            self._r     = r
            self._bcol  = border_color
            self._bw    = border_w

        def wrap(self, availWidth, availHeight):
            self._tw, self._th = self._table.wrap(self._avail, availHeight)
            return self._tw, self._th

        def draw(self):
            cv = self.canv
            cv.saveState()
            cv.clipPath(rr_path(cv, 0, 0, self._tw, self._th, self._r), fill=0, stroke=0)
            self._table.drawOn(cv, 0, 0)
            cv.restoreState()
            if self._bcol:
                cv.setStrokeColor(self._bcol)
                cv.setLineWidth(self._bw)
                cv.drawPath(rr_path(cv, 0, 0, self._tw, self._th, self._r), fill=0, stroke=1)

    class SectionHeading(Flowable):
        """Orange left-bar section title."""
        def __init__(self, text, width):
            Flowable.__init__(self)
            self.text   = text
            self._avail = width
            self._h     = 9 * mm

        def wrap(self, availWidth, availHeight):
            return self._avail, self._h

        def draw(self):
            cv = self.canv
            cv.setFillColor(C_LIGHT_BG)
            cv.rect(0, 0, self._avail, self._h, fill=1, stroke=0)
            cv.setFillColor(C_PRIMARY)
            cv.rect(0, 0, 2.5, self._h, fill=1, stroke=0)
            cv.setFillColor(C_PRIMARY_DK)
            cv.setFont("Helvetica-Bold", 9)
            cv.drawString(5*mm, 3*mm, self.text.upper())

    class InfoStrip(Flowable):
        """Date + Prepared-by + Quotation No. row."""
        def __init__(self, date_str, by_str, width, qnum=""):
            Flowable.__init__(self)
            self._date  = date_str
            self._by    = by_str
            self._qnum  = qnum
            self._avail = width
            self._h     = 11 * mm

        def wrap(self, availWidth, availHeight):
            return self._avail, self._h

        def draw(self):
            cv = self.canv
            h  = self._h
            w  = self._avail
            cv.setFillColor(colors.HexColor("#f8f4f1"))
            cv.rect(0, 0, w, h, fill=1, stroke=0)
            cv.setStrokeColor(C_BORDER)
            cv.setLineWidth(0.5)
            cv.rect(0, 0, w, h, fill=0, stroke=1)

            icon_sq = 7 * mm
            ic_y    = 2 * mm

            # ── Date column ──
            cv.setFillColor(C_LIGHT_BG)
            cv.setStrokeColor(C_BORDER)
            cv.setLineWidth(0.4)
            cv.rect(3*mm, ic_y, icon_sq, icon_sq, fill=1, stroke=1)
            cv.setFillColor(C_PRIMARY)
            cv.setFont("Helvetica-Bold", 6)
            cv.drawCentredString(3*mm + icon_sq/2, ic_y + 2*mm, "CAL")
            cv.setFillColor(C_LABEL)
            cv.setFont("Helvetica", 6.5)
            cv.drawString(13*mm, 7*mm, "Date")
            cv.setFillColor(C_TEXT)
            cv.setFont("Helvetica-Bold", 8.5)
            cv.drawString(13*mm, 2.5*mm, self._date)

            # ── Prepared by column ──
            pb_x = w / 3
            cv.setFillColor(C_LIGHT_BG)
            cv.setStrokeColor(C_BORDER)
            cv.rect(pb_x, ic_y, icon_sq, icon_sq, fill=1, stroke=1)
            cv.setFillColor(C_PRIMARY)
            cv.setFont("Helvetica-Bold", 6)
            cv.drawCentredString(pb_x + icon_sq/2, ic_y + 2*mm, "USR")
            cv.setFillColor(C_LABEL)
            cv.setFont("Helvetica", 6.5)
            cv.drawString(pb_x + 10*mm, 7*mm, "Prepared by")
            cv.setFillColor(C_TEXT)
            cv.setFont("Helvetica-Bold", 8.5)
            cv.drawString(pb_x + 10*mm, 2.5*mm, self._by)

            # ── Quotation No. column ──
            qx = w * 2 / 3
            cv.setFillColor(C_LIGHT_BG)
            cv.setStrokeColor(C_BORDER)
            cv.rect(qx, ic_y, icon_sq, icon_sq, fill=1, stroke=1)
            cv.setFillColor(C_PRIMARY)
            cv.setFont("Helvetica-Bold", 5)
            cv.drawCentredString(qx + icon_sq/2, ic_y + 2*mm, "REF")
            cv.setFillColor(C_LABEL)
            cv.setFont("Helvetica", 6.5)
            cv.drawString(qx + 10*mm, 7*mm, "Quotation No.")
            cv.setFillColor(C_TEXT)
            cv.setFont("Helvetica-Bold", 8)
            cv.drawString(qx + 10*mm, 2.5*mm, self._qnum)

    class TermsSignaturePanel(Flowable):
        """Full-width Terms & Notes strip with dashed Authorised Signature box on right."""
        def __init__(self, width, terms_text):
            Flowable.__init__(self)
            self._w    = width
            self._text = terms_text

        def wrap(self, aW, aH):
            self.width = self._w
            self.height = 36 * mm
            return self.width, self.height

        def draw(self):
            cv = self.canv
            W, H = self._w, self.height
            sig_w, sig_h = 48 * mm, 22 * mm
            sig_x = W - sig_w
            text_w = sig_x - 6 * mm

            # Top divider
            cv.setStrokeColor(C_BORDER)
            cv.setLineWidth(0.6)
            cv.line(0, H, W, H)

            # "TERMS & NOTES" label
            cv.setFillColor(C_LABEL)
            cv.setFont("Helvetica-Bold", 7.5)
            cv.drawString(0, H - 7 * mm, "TERMS & NOTES")

            # Body text (word-wrapped manually)
            cv.setFont("Helvetica", 7.5)
            cv.setFillColor(colors.HexColor("#7a6050"))
            from reportlab.lib.utils import simpleSplit
            lines = simpleSplit(self._text, "Helvetica", 7.5, text_w)
            line_h = 10
            ty = H - 8 * mm - line_h
            for line in lines:
                if ty < 0:
                    break
                cv.drawString(0, ty, line)
                ty -= line_h

            # Dashed signature box
            cv.setStrokeColor(colors.HexColor("#d49060"))
            cv.setLineWidth(0.8)
            cv.setDash(4, 3)
            cv.rect(sig_x, H - sig_h - 2 * mm, sig_w, sig_h, fill=0, stroke=1)
            cv.setDash()

            # "Authorised Signature" label
            cv.setFillColor(C_LABEL)
            cv.setFont("Helvetica", 7.5)
            label = "Authorised Signature"
            label_w = cv.stringWidth(label, "Helvetica", 7.5)
            cv.drawString(sig_x + (sig_w - label_w) / 2, H - sig_h - 7 * mm, label)

    class CostWithPricePanel(Flowable):
        """Cost breakdown table (left) + total price panel (right), side-by-side."""
        def __init__(self, cost_data, bold_rows, total_row_idx, total_price,
                     left_w, right_w, qty=1):
            Flowable.__init__(self)
            self._cost_data     = cost_data
            self._bold_rows     = bold_rows
            self._tri           = total_row_idx
            self._total_price   = total_price
            self._lw            = left_w
            self._rw            = right_w
            self._gap           = 5 * mm
            self._qty           = qty

        def _build_cost_table(self):
            col_w = [self._lw - 30*mm, 30*mm]
            cmds = [
                ("FONTSIZE",      (0, 0), (-1, -1), 8),
                ("FONTNAME",      (0, 0), (-1, 0),  "Helvetica-Bold"),
                ("TEXTCOLOR",     (0, 0), (-1, 0),  C_WHITE),
                ("BACKGROUND",    (0, 0), (-1, 0),  C_PRIMARY_DK),
                ("ALIGN",         (1, 0), (1, -1),  "RIGHT"),
                ("INNERGRID",     (0, 0), (-1, -1), 0.4, C_BORDER),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING",    (0, 0), (-1, -1), 4),
                ("LEFTPADDING",   (0, 0), (0, -1),  5),
                ("RIGHTPADDING",  (1, 0), (1, -1),  5),
                ("BACKGROUND",    (0, self._tri), (-1, self._tri), C_PRIMARY),
                ("TEXTCOLOR",     (0, self._tri), (-1, self._tri), C_WHITE),
                ("FONTNAME",      (0, self._tri), (-1, self._tri), "Helvetica-Bold"),
                ("FONTSIZE",      (0, self._tri), (-1, self._tri), 9),
            ]
            for ri in range(1, len(self._cost_data)):
                bg = C_WHITE if ri % 2 == 1 else C_ROW_ALT
                cmds.append(("BACKGROUND", (0, ri), (-1, ri), bg))
            for ri in self._bold_rows:
                if ri == 0:
                    continue
                cmds.append(("FONTNAME",  (0, ri), (-1, ri), "Helvetica-Bold"))
                cmds.append(("TEXTCOLOR", (0, ri), (0, ri),  C_PRIMARY_DK))
                cmds.append(("TEXTCOLOR", (1, ri), (1, ri),  C_TEXT))
            t = Table(self._cost_data, colWidths=col_w)
            t.setStyle(TableStyle(cmds))
            return t

        def wrap(self, availWidth, availHeight):
            self._ct = self._build_cost_table()
            _, self._ct_h = self._ct.wrap(self._lw, availHeight)
            self._h = max(self._ct_h, 92*mm)
            return self._lw + self._gap + self._rw, self._h

        def draw(self):
            cv  = self.canv
            h   = self._h
            lw  = self._lw
            rw  = self._rw
            gap = self._gap
            ct_h = self._ct_h

            ct_y = (h - ct_h) / 2 if h > ct_h else 0
            cv.saveState()
            cv.translate(0, ct_y)
            cv.clipPath(rr_path(cv, 0, 0, lw, ct_h, 2*mm), fill=0, stroke=0)
            self._ct.drawOn(cv, 0, 0)
            cv.restoreState()
            cv.setStrokeColor(C_BORDER)
            cv.setLineWidth(0.7)
            cv.drawPath(rr_path(cv, 0, ct_y, lw, ct_h, 2*mm), fill=0, stroke=1)

            px = lw + gap
            p_bg = rr_path(cv, px, 0, rw, h, 3*mm)
            cv.setFillColor(C_LIGHT_BG)
            cv.drawPath(p_bg, fill=1, stroke=0)
            cv.setStrokeColor(C_BORDER)
            cv.setLineWidth(0.6)
            cv.drawPath(p_bg, fill=0, stroke=1)

            cv.setFillColor(C_PRIMARY)
            cv.rect(px, h - 6*mm, rw, 6*mm, fill=1, stroke=0)

            cx      = px + rw / 2
            icon_cy = h - 6*mm - 14*mm - 5*mm
            cv.setFillColor(C_LIGHT_BG)
            cv.setStrokeColor(C_BORDER)
            cv.setLineWidth(1)
            cv.circle(cx, icon_cy, 14*mm, fill=1, stroke=1)
            cv.setStrokeColor(C_PRIMARY)
            cv.setLineWidth(1.5)
            bx, by, bsz = cx - 5*mm, icon_cy - 4*mm, 10*mm
            cv.rect(bx, by, bsz, bsz, fill=0, stroke=1)
            cv.line(bx, by + bsz*0.6, bx + bsz, by + bsz*0.6)
            cv.line(bx + bsz*0.5, by + bsz, bx + bsz*0.5, by + bsz*0.6)

            label_y = icon_cy - 14*mm - 5*mm
            panel_label = f"TOTAL PRICE ({self._qty} {'box' if self._qty == 1 else 'boxes'})"
            cv.setFont("Helvetica-Bold", 6.5)
            cv.setFillColor(C_LABEL)
            cv.drawCentredString(cx, label_y, panel_label)
            cv.setStrokeColor(C_BORDER)
            cv.setLineWidth(0.5)
            cv.setDash(2, 3)
            cv.line(px + 4*mm, label_y - 3*mm, px + rw - 4*mm, label_y - 3*mm)
            cv.setDash()
            cv.setFont("Helvetica-Bold", 18)
            cv.setFillColor(C_PRIMARY_DK)
            cv.drawCentredString(cx, label_y - 14*mm, f"Rs.{self._total_price:.2f}")

            cv.setFillColor(C_PRIMARY_DK)
            cv.rect(px + 3*mm, 3*mm, rw - 6*mm, 12*mm, fill=1, stroke=0)
            cv.setFont("Helvetica-Bold", 7)
            cv.setFillColor(C_WHITE)
            cv.drawCentredString(cx, 11*mm, "Thank you for your business!")
            cv.setFont("Helvetica", 6.5)
            cv.drawCentredString(cx, 6.5*mm, "We look forward to serving you.")

    # ── Assemble flowable elements ────────────────────────────────
    elements = []

    elements.append(InfoStrip(q.created_at.strftime("%d %b %Y"), prepared_by, CONTENT_W, qnum=q.quotation_number))
    elements.append(Spacer(1, 5*mm))

    # Customer Details
    if q.customer_name or q.customer_company or q.customer_phone \
            or q.customer_email or q.customer_address:
        cust_fields = []
        if q.customer_name:    cust_fields.append(("Name",    q.customer_name))
        if q.customer_company: cust_fields.append(("Company", q.customer_company))
        if q.customer_phone:   cust_fields.append(("Phone",   q.customer_phone))
        if q.customer_email:   cust_fields.append(("Email",   q.customer_email))
        if q.customer_address: cust_fields.append(("Address", q.customer_address))
        cust_table = Table(
            [[lbl, val] for lbl, val in cust_fields],
            colWidths=[28*mm, CONTENT_W - 28*mm],
        )
        cust_cmds = [
            ("FONTSIZE",      (0, 0), (-1, -1), 8.5),
            ("FONTNAME",      (0, 0), (0, -1),  "Helvetica-Bold"),
            ("FONTNAME",      (1, 0), (1, -1),  "Helvetica-Bold"),
            ("TEXTCOLOR",     (0, 0), (0, -1),  C_LABEL),
            ("TEXTCOLOR",     (1, 0), (1, -1),  C_TEXT),
            ("BACKGROUND",    (0, 0), (0, -1),  C_LIGHT_BG),
            ("INNERGRID",     (0, 0), (-1, -1), 0.4, C_BORDER),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING",    (0, 0), (-1, -1), 5),
            ("LEFTPADDING",   (0, 0), (-1, -1), 6),
            ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ]
        for i in range(len(cust_fields)):
            bg = C_WHITE if i % 2 == 0 else C_ROW_ALT
            cust_cmds.append(("BACKGROUND", (1, i), (1, i), bg))
        cust_table.setStyle(TableStyle(cust_cmds))
        elements.append(KeepTogether([
            SectionHeading("Customer Details", CONTENT_W),
            Spacer(1, 1*mm),
            RoundedTable(cust_table, CONTENT_W, r=2*mm, border_color=C_BORDER),
        ]))
        elements.append(Spacer(1, 5*mm))

    # Box Specifications
    spec_data = [
        ["Box Name",                  q.box_name,
         "Ply Count",                 f"{q.ply_count} Ply"],
        ["Dimensions (L\xd7W\xd7H)",  f"{q.length} \xd7 {q.width} \xd7 {q.height} mm",
         "Number of Ups",             str(q.number_of_ups)],
        ["Cutting Length",            f"{sc.get('cuttingLengthMm')} mm ({sc.get('cuttingLengthInch'):.2f}\")",
         "Decal Size",                f"{sc.get('decalSizeMm')} mm ({sc.get('decalSizeInch'):.2f}\")"],
        ["Sheet Area",                f"{sc.get('areaSqM', 0):.4f} m\xb2", "", ""],
    ]
    spec_table = Table(spec_data, colWidths=[38*mm, 60*mm, 32*mm, 50*mm])
    spec_table.setStyle(TableStyle([
        ("FONTSIZE",      (0, 0), (-1, -1), 8),
        ("FONTNAME",      (0, 0), (0, -1),  "Helvetica-Bold"),
        ("FONTNAME",      (2, 0), (2, -1),  "Helvetica-Bold"),
        ("TEXTCOLOR",     (0, 0), (0, -1),  C_LABEL),
        ("TEXTCOLOR",     (2, 0), (2, -1),  C_LABEL),
        ("TEXTCOLOR",     (1, 0), (1, -1),  C_TEXT),
        ("TEXTCOLOR",     (3, 0), (3, -1),  C_TEXT),
        ("FONTNAME",      (1, 0), (1, -1),  "Helvetica"),
        ("FONTNAME",      (3, 0), (3, -1),  "Helvetica"),
        ("BACKGROUND",    (0, 0), (0, -1),  C_LIGHT_BG),
        ("BACKGROUND",    (2, 0), (2, -1),  C_LIGHT_BG),
        ("INNERGRID",     (0, 0), (-1, -1), 0.4, C_BORDER),
        ("LINEAFTER",     (1, 0), (1, -1),  0.4, C_BORDER),
        ("ROWBACKGROUNDS",(0, 0), (-1, -1), [C_WHITE, C_ROW_ALT]),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
        ("TOPPADDING",    (0, 0), (-1, -1), 4.5),
        ("LEFTPADDING",   (0, 0), (-1, -1), 5),
    ]))
    elements.append(KeepTogether([
        SectionHeading("Box Specifications", CONTENT_W),
        Spacer(1, 1*mm),
        RoundedTable(spec_table, CONTENT_W, r=2*mm, border_color=C_BORDER),
    ]))
    elements.append(Spacer(1, 5*mm))

    # Paper Specification — full-width modern table
    C_TYPE_LINER  = colors.HexColor("#ea580c")
    C_TYPE_FLUTE  = colors.HexColor("#b45309")
    C_HDR_TEXT    = colors.white
    C_ROW_SEP     = colors.HexColor("#f0e8e0")
    C_NAME_TEXT   = colors.HexColor("#1a0c06")

    if is_admin:
        layer_header = ["Layer", "BF", "GSM", "FF", "Rate / kg", "Type"]
        _extra = (CONTENT_W - 72*mm - 22*mm*5)
        layer_col_w  = [72*mm + _extra, 22*mm, 22*mm, 22*mm, 22*mm, 22*mm]
    else:
        layer_header = ["Layer", "BF", "GSM", "FF", "Type"]
        _extra = (CONTENT_W - 80*mm - 25.5*mm*4)
        layer_col_w  = [80*mm + _extra, 25.5*mm, 25.5*mm, 25.5*mm, 25.5*mm]

    layer_rows = [layer_header]
    for layer in q.layers:
        row = [
            layer["name"],
            f"{layer['bf']}",
            f"{layer['gsm']}",
            f"{layer['ff']}" if layer["isFlute"] else "\u2014",
        ]
        if is_admin:
            row.append(f"Rs.{layer.get('ratePerKg', 0):.2f}")
        row.append("Flute" if layer["isFlute"] else "Liner")
        layer_rows.append(row)

    n_lr = len(layer_rows)
    type_col = len(layer_header) - 1

    layer_cmds = [
        # Header row
        ("BACKGROUND",    (0, 0), (-1, 0),    C_TABLE_HDR),
        ("TEXTCOLOR",     (0, 0), (-1, 0),    C_HDR_TEXT),
        ("FONTNAME",      (0, 0), (-1, 0),    "Helvetica-Bold"),
        ("FONTSIZE",      (0, 0), (-1, 0),    8.5),
        ("BOTTOMPADDING", (0, 0), (-1, 0),    6),
        ("TOPPADDING",    (0, 0), (-1, 0),    6),
        ("ALIGN",         (0, 0), (-1, 0),    "LEFT"),
        ("ALIGN",         (1, 0), (-1, 0),    "CENTER"),
        # Data rows
        ("FONTNAME",      (0, 1), (0, -1),    "Helvetica-Bold"),
        ("FONTNAME",      (1, 1), (-1, -1),   "Helvetica"),
        ("FONTSIZE",      (0, 1), (-1, -1),   8),
        ("TEXTCOLOR",     (0, 1), (0, -1),    C_NAME_TEXT),
        ("TEXTCOLOR",     (1, 1), (-2, -1),   colors.HexColor("#4a3020")),
        ("ALIGN",         (1, 1), (-1, -1),   "CENTER"),
        ("BOTTOMPADDING", (0, 1), (-1, -1),   7),
        ("TOPPADDING",    (0, 1), (-1, -1),   7),
        # Left padding for Layer column
        ("LEFTPADDING",   (0, 0), (0, -1),    8),
        ("LEFTPADDING",   (1, 0), (-1, -1),   4),
        ("RIGHTPADDING",  (0, 0), (-1, -1),   4),
        # Row separators only (no vertical grid lines)
        ("LINEBELOW",     (0, 0), (-1, -2),   0.5, C_ROW_SEP),
        ("LINEBELOW",     (0, -1), (-1, -1),  0,   colors.white),
        # No outer box — handled by RoundedTable border
        ("BOX",           (0, 0), (-1, -1),   0,   colors.white),
    ]

    # Alternating row backgrounds
    for i in range(1, n_lr):
        bg = C_WHITE if i % 2 == 1 else C_ROW_ALT
        layer_cmds.append(("BACKGROUND", (0, i), (-1, i), bg))

    # Type column colour-coding
    for i in range(1, n_lr):
        is_flute = q.layers[i - 1].get("isFlute", False)
        col_c = C_TYPE_FLUTE if is_flute else C_TYPE_LINER
        layer_cmds.append(("TEXTCOLOR",  (type_col, i), (type_col, i), col_c))
        layer_cmds.append(("FONTNAME",   (type_col, i), (type_col, i), "Helvetica-Bold"))

    layer_table = Table(layer_rows, colWidths=layer_col_w)
    layer_table.setStyle(TableStyle(layer_cmds))
    elements.append(KeepTogether([
        SectionHeading("Paper Specification", CONTENT_W),
        Spacer(1, 1*mm),
        RoundedTable(layer_table, CONTENT_W, r=2*mm, border_color=C_BORDER),
    ]))
    elements.append(Spacer(1, 5*mm))

    # Cost Breakdown + Total Price Panel
    cost_data = [["Cost Component", "Amount (Rs.)"]]
    bold_cost_rows = [0]
    pdf_qty         = q.quantity if q.quantity > 0 else 1
    pdf_single      = cc.get('boxPriceWithTax', 0)
    pdf_total       = pdf_single * pdf_qty

    if is_admin:
        cost_data += [
            ["Net Paper Cost",                              f"Rs.{cc.get('netPaperCost',0):.2f}"],
            [f"Waste Cost ({ci.get('wastePercent',3)}%)",   f"Rs.{cc.get('wasteCost',0):.2f}"],
            ["Gross Paper Cost",                            f"Rs.{cc.get('grossPaperCost',0):.2f}"],
            ["Conversion Cost",                             f"Rs.{cc.get('conversionCost',0):.2f}"],
            ["Overhead Charges",                            f"Rs.{float(ci.get('overheadCharges',0)):.2f}"],
            ["Box MFG Cost",                                f"Rs.{cc.get('boxMfgCost',0):.2f}"],
            [f"Profit ({ci.get('profitPercent',15)}%)",     f"Rs.{cc.get('boxPrice',0)-cc.get('boxMfgCost',0):.2f}"],
            ["Box Price (before tax)",                      f"Rs.{cc.get('boxPrice',0):.2f}"],
            [f"Tax ({ci.get('taxPercent',0)}%)",            f"Rs.{cc.get('boxPriceWithTax',0)-cc.get('boxPrice',0):.2f}"],
            ["Single Box Price (incl. Tax)",                f"Rs.{pdf_single:.2f}"],
            [f"Quantity",                                   f"{pdf_qty} boxes"],
            [f"TOTAL PRICE ({pdf_qty} boxes)",              f"Rs.{pdf_total:.2f}"],
        ]
        bold_cost_rows += [3, 6, 8, 10, 12]
        total_row_idx = 12
    else:
        cost_data += [
            ["Box Price (before tax)",                      f"Rs.{cc.get('boxPrice',0):.2f}"],
            [f"Tax ({ci.get('taxPercent',0)}%)",            f"Rs.{cc.get('boxPriceWithTax',0)-cc.get('boxPrice',0):.2f}"],
            ["Single Box Price (incl. Tax)",                f"Rs.{pdf_single:.2f}"],
            [f"Quantity",                                   f"{pdf_qty} boxes"],
            [f"TOTAL PRICE ({pdf_qty} boxes)",              f"Rs.{pdf_total:.2f}"],
        ]
        bold_cost_rows += [1, 3, 5]
        total_row_idx = 5

    left_w  = 110 * mm
    right_w = CONTENT_W - left_w - 5*mm
    elements.append(KeepTogether([
        SectionHeading("Cost Breakdown", CONTENT_W),
        Spacer(1, 1*mm),
        CostWithPricePanel(
            cost_data, bold_cost_rows, total_row_idx,
            pdf_total,
            left_w, right_w,
            qty=pdf_qty,
        ),
    ]))

    # ── Terms & Notes + Authorised Signature ──────────────────────
    elements.append(Spacer(1, 6*mm))
    terms_text = (
        "This is a computer-generated quotation. Prices are indicative and subject to revision. "
        "All dimensions in mm. GST applicable as per prevailing rates. "
        "Valid for 30 days from date of issue."
    )
    elements.append(TermsSignaturePanel(CONTENT_W, terms_text))

    # ── Build document with dynamic page breaks ───────────────────
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=HEADER_H + 8*mm,
        bottomMargin=FOOTER_H + 4*mm,
    )
    doc.build(elements, onFirstPage=draw_page, onLaterPages=draw_page)

    buffer.seek(0)
    response = HttpResponse(buffer, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{q.quotation_number}.pdf"'
    return response


@login_required
@require_POST
def delete_quotation(request, pk):
    q = get_object_or_404(Quotation, pk=pk)
    if not request.user.is_admin and q.user != request.user:
        return redirect("dashboard")
    q.delete()
    messages.success(request, "Quotation deleted.")
    return redirect("dashboard")


@login_required
def profile_view(request):
    user = request.user
    if request.method == "POST":
        form = ProfileForm(request.POST, instance=user)
        if form.is_valid():
            current_pw = form.cleaned_data.get("current_password")
            new_pw = form.cleaned_data.get("new_password")
            if new_pw:
                if not user.check_password(current_pw):
                    messages.error(request, "Current password is incorrect.")
                    return render(request, "calculator/profile.html", {"form": form})
                user.set_password(new_pw)
            form.save()
            messages.success(request, "Profile updated successfully!")
            login(request, user)
            return redirect("profile")
    else:
        form = ProfileForm(instance=user)
    return render(request, "calculator/profile.html", {"form": form})


@login_required
def admin_panel(request):
    if not request.user.is_admin:
        return redirect("dashboard")
    all_users = User.objects.exclude(is_superuser=True).annotate(
        quotation_count=Count("quotations"),
    ).order_by("-date_joined")
    pending_users = all_users.filter(is_approved=False)
    total_q = Quotation.objects.count()
    from django.utils import timezone
    first_of_month = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month_q = Quotation.objects.filter(created_at__gte=first_of_month).count()
    paper_rates = PaperRate.objects.all()
    cost_settings = CostSettings.get_settings()
    return render(request, "calculator/admin_panel.html", {
        "all_users": all_users,
        "pending_users": pending_users,
        "total_q": total_q,
        "month_q": month_q,
        "paper_rates": paper_rates,
        "cost_settings": cost_settings,
    })


@login_required
def get_paper_rate(request):
    try:
        bf = float(request.GET.get("bf", 0))
        gsm = float(request.GET.get("gsm", 0))
        rate = PaperRate.objects.filter(bf=bf, gsm=gsm).first()
        if rate:
            return JsonResponse({"found": True, "rate": rate.rate_per_kg})
        return JsonResponse({"found": False, "rate": None})
    except (ValueError, TypeError):
        return JsonResponse({"found": False, "rate": None})


@login_required
@require_POST
def save_paper_rate(request):
    if not request.user.is_admin:
        return JsonResponse({"error": "Forbidden"}, status=403)
    try:
        bf = float(request.POST.get("bf"))
        gsm = float(request.POST.get("gsm"))
        rate = float(request.POST.get("rate_per_kg"))
        obj, created = PaperRate.objects.update_or_create(
            bf=bf, gsm=gsm,
            defaults={"rate_per_kg": rate},
        )
        messages.success(request, f"Rate saved: BF={bf}, GSM={gsm} → ₹{rate}/kg")
    except (ValueError, TypeError, Exception) as e:
        messages.error(request, f"Error saving rate: {e}")
    return redirect("admin_panel")


@login_required
@require_POST
def delete_paper_rate(request, pk):
    if not request.user.is_admin:
        return redirect("dashboard")
    rate = get_object_or_404(PaperRate, pk=pk)
    rate.delete()
    messages.success(request, "Rate entry deleted.")
    return redirect("admin_panel")


@login_required
@require_POST
def save_cost_settings(request):
    if not request.user.is_admin:
        return redirect("dashboard")
    try:
        cs = CostSettings.get_settings()
        cs.waste_percent = float(request.POST.get("waste_percent", cs.waste_percent))
        cs.conversion_cost_per_kg = float(request.POST.get("conversion_cost_per_kg", cs.conversion_cost_per_kg))
        cs.overhead_charges = float(request.POST.get("overhead_charges", cs.overhead_charges))
        cs.profit_percent = float(request.POST.get("profit_percent", cs.profit_percent))
        cs.tax_percent = float(request.POST.get("tax_percent", cs.tax_percent))
        cs.save()
        messages.success(request, "Cost settings updated successfully.")
    except Exception as e:
        messages.error(request, f"Error updating settings: {e}")
    return redirect("admin_panel")


@login_required
@require_POST
def toggle_user(request, username):
    if not request.user.is_admin:
        return redirect("dashboard")
    user = get_object_or_404(User, username=username)
    user.is_disabled = not user.is_disabled
    user.save()
    status = "disabled" if user.is_disabled else "enabled"
    messages.success(request, f"User {username} has been {status}.")
    return redirect("admin_panel")


@login_required
@require_POST
def toggle_admin(request, username):
    if not request.user.is_admin:
        return redirect("dashboard")
    user = get_object_or_404(User, username=username)
    if user.username == request.user.username:
        messages.error(request, "You cannot change your own admin status.")
        return redirect("admin_panel")
    user.is_staff = not user.is_staff
    user.save()
    status = "granted admin access" if user.is_staff else "revoked admin access"
    messages.success(request, f"User {username} has been {status}.")
    return redirect("admin_panel")


@login_required
@require_POST
def approve_user(request, username):
    if not request.user.is_admin:
        return redirect("dashboard")
    user = get_object_or_404(User, username=username)
    user.is_approved = True
    user.save()
    # Notify user by email
    domain = request.get_host()
    protocol = "https" if request.is_secure() else "http"
    login_url = f"{protocol}://{domain}/login/"
    body = render_to_string("calculator/email/user_approved.txt", {
        "user": user,
        "login_url": login_url,
        "domain": domain,
    })
    try:
        send_mail(
            "BoxCraft Pro — Your account has been approved!",
            body,
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
            fail_silently=True,
        )
    except Exception:
        pass
    messages.success(request, f"User {username} has been approved and notified by email.")
    return redirect("admin_panel")


@login_required
@require_POST
def delete_user(request, username):
    if not request.user.is_admin:
        return redirect("dashboard")
    user = get_object_or_404(User, username=username)
    user.delete()
    messages.success(request, f"User {username} deleted.")
    return redirect("admin_panel")


@login_required
def box_visualizer(request):
    if not request.user.is_admin:
        return redirect("dashboard")
    return render(request, "calculator/box_visualizer.html")


@login_required
def edit_user(request, username):
    if not request.user.is_admin:
        return redirect("dashboard")
    user = get_object_or_404(User, username=username)
    if request.method == "POST":
        user.first_name = request.POST.get("first_name", "")
        user.last_name = request.POST.get("last_name", "")
        user.email = request.POST.get("email", "")
        user.is_staff = request.POST.get("is_admin") == "on"
        user.is_disabled = request.POST.get("is_disabled") == "on"
        new_pw = request.POST.get("new_password", "").strip()
        if new_pw:
            user.set_password(new_pw)
        user.save()
        messages.success(request, f"User '{username}' updated.")
        return redirect("admin_panel")
    quotation_count = user.quotations.count()
    return render(request, "calculator/edit_user.html", {"edited_user": user, "quotation_count": quotation_count})


@login_required
def edit_quotation(request, pk):
    q = get_object_or_404(Quotation, pk=pk)
    if not request.user.is_admin and q.user != request.user:
        return redirect("dashboard")

    if request.method == "POST":
        # Basic info
        q.box_name = request.POST.get("box_name", q.box_name)
        q.length = float(request.POST.get("length", q.length))
        q.width = float(request.POST.get("width", q.width))
        q.height = float(request.POST.get("height", q.height))
        q.number_of_ups = int(request.POST.get("number_of_ups", q.number_of_ups))
        q.quantity = int(request.POST.get("quantity", q.quantity))
        # Layers
        layers = q.layers
        for i, layer in enumerate(layers):
            layer["bf"] = float(request.POST.get(f"bf_{i}", layer["bf"]))
            layer["gsm"] = float(request.POST.get(f"gsm_{i}", layer["gsm"]))
            layer["ratePerKg"] = float(request.POST.get(f"ratePerKg_{i}", layer["ratePerKg"]))
            if layer.get("isFlute"):
                layer["ff"] = float(request.POST.get(f"ff_{i}", layer.get("ff", 1.4)))
        q.layers = layers
        # Cost inputs
        ci = q.cost_inputs
        ci["wastePercent"] = float(request.POST.get("wastePercent", ci.get("wastePercent", 3)))
        ci["conversionCostPerKg"] = float(request.POST.get("conversionCostPerKg", ci.get("conversionCostPerKg", 9)))
        ci["overheadCharges"] = float(request.POST.get("overheadCharges", ci.get("overheadCharges", 0)))
        ci["profitPercent"] = float(request.POST.get("profitPercent", ci.get("profitPercent", 15)))
        ci["taxPercent"] = float(request.POST.get("taxPercent", ci.get("taxPercent", 12)))
        q.cost_inputs = ci
        # Customer
        q.customer_name = request.POST.get("customer_name", q.customer_name)
        q.customer_company = request.POST.get("customer_company", q.customer_company)
        q.customer_address = request.POST.get("customer_address", q.customer_address)
        q.customer_phone = request.POST.get("customer_phone", q.customer_phone)
        q.customer_email = request.POST.get("customer_email", q.customer_email)
        # Recalculate
        dims = {"length": q.length, "width": q.width, "height": q.height,
                "numberOfUps": q.number_of_ups, "plyCount": q.ply_count}
        q.sheet_calc = calc_sheet(dims)
        q.cost_calc = calc_costs(layers, q.sheet_calc, ci)
        q.save()
        messages.success(request, "Quotation updated successfully.")
        return redirect("quotation_detail", pk=pk)

    return render(request, "calculator/edit_quotation.html", {
        "q": q,
        "is_admin": request.user.is_admin,
    })


def forgot_password(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    if request.method == "POST":
        email = request.POST.get("email", "").strip()
        if not email:
            messages.error(request, "Please enter your email address.")
            return render(request, "calculator/forgot_password.html")
        try:
            user = User.objects.get(email__iexact=email)
        except User.DoesNotExist:
            messages.success(request, "If an account with that email exists, a reset link has been sent.")
            return render(request, "calculator/forgot_password.html")

        reset_token = PasswordResetToken.create_for_user(user, hours=24)
        domain = request.get_host()
        protocol = "https" if request.is_secure() else "http"
        reset_url = f"{protocol}://{domain}/password-reset/{reset_token.token}/"

        subject = "BoxCraft Pro — Password Reset"
        body = render_to_string("calculator/email/password_reset.txt", {
            "user": user,
            "reset_url": reset_url,
            "domain": domain,
        })
        try:
            send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=False)
        except Exception:
            messages.error(request, "Failed to send email. Please try again later.")
            return render(request, "calculator/forgot_password.html")

        return redirect("password_reset_done")

    return render(request, "calculator/forgot_password.html")


def password_reset_done(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    return render(request, "calculator/password_reset_done.html")


def password_reset_confirm(request, token):
    if request.user.is_authenticated:
        return redirect("dashboard")

    try:
        reset_token = PasswordResetToken.objects.select_related("user").get(token=token)
    except PasswordResetToken.DoesNotExist:
        return render(request, "calculator/password_reset_invalid.html")

    if not reset_token.is_valid():
        return render(request, "calculator/password_reset_invalid.html")

    user = reset_token.user

    if request.method == "POST":
        form = SetPasswordForm(user, request.POST)
        if form.is_valid():
            form.save()
            reset_token.used = True
            reset_token.save(update_fields=["used"])
            messages.success(request, "Your password has been reset. You can now sign in.")
            return redirect("password_reset_complete")
        else:
            for field, errs in form.errors.items():
                for e in errs:
                    messages.error(request, e)
    else:
        form = SetPasswordForm(user)

    return render(request, "calculator/password_reset_confirm.html", {"form": form, "token": token})


def password_reset_complete(request):
    return render(request, "calculator/password_reset_complete.html")
