CUTTING_MARGIN_MM = 50
DECAL_MARGIN_MM = 20

LAYER_NAMES = {
    3: [
        {"name": "Top Liner", "isFlute": False},
        {"name": "Flute B", "isFlute": True},
        {"name": "Bottom Liner", "isFlute": False},
    ],
    5: [
        {"name": "Top Liner", "isFlute": False},
        {"name": "Flute B", "isFlute": True},
        {"name": "Middle Liner", "isFlute": False},
        {"name": "Flute C", "isFlute": True},
        {"name": "Bottom Liner", "isFlute": False},
    ],
    7: [
        {"name": "Top Liner", "isFlute": False},
        {"name": "Flute A", "isFlute": True},
        {"name": "Second Liner", "isFlute": False},
        {"name": "Flute B", "isFlute": True},
        {"name": "Third Liner", "isFlute": False},
        {"name": "Flute C", "isFlute": True},
        {"name": "Bottom Liner", "isFlute": False},
    ],
}

DEFAULT_LAYER = {"bf": 14.0, "gsm": 120, "ratePerKg": 28.0, "ff": 1.4}


def get_default_layers(ply_count):
    names = LAYER_NAMES.get(ply_count, LAYER_NAMES[5])
    layers = []
    for n in names:
        layer = {**DEFAULT_LAYER, "name": n["name"], "isFlute": n["isFlute"]}
        layers.append(layer)
    return layers


def calc_sheet(dims):
    length = dims["length"]
    width = dims["width"]
    height = dims["height"]
    number_of_ups = dims["numberOfUps"]
    cutting_margin = CUTTING_MARGIN_MM
    decal_margin = DECAL_MARGIN_MM
    cutting_length_mm = 2 * (length + width) + cutting_margin
    decal_size_mm = (width + height) * number_of_ups + decal_margin
    cutting_length_inch = round(cutting_length_mm / 25.4, 2)
    decal_size_inch = round(decal_size_mm / 25.4, 2)
    area_sq_m = (cutting_length_mm / 1000) * (decal_size_mm / 1000)
    return {
        "cuttingLengthMm": cutting_length_mm,
        "cuttingLengthInch": cutting_length_inch,
        "decalSizeMm": decal_size_mm,
        "decalSizeInch": decal_size_inch,
        "areaSqM": round(area_sq_m, 6),
        "cuttingMargin": cutting_margin,
        "decalMargin": decal_margin,
    }


def calc_costs(layers, sheet, cost_inputs):
    area_sq_m = sheet["areaSqM"]
    waste_percent = cost_inputs["wastePercent"]
    conversion_cost_per_kg = cost_inputs["conversionCostPerKg"]
    overhead_charges = cost_inputs["overheadCharges"]
    profit_percent = cost_inputs["profitPercent"]
    tax_percent = cost_inputs["taxPercent"]

    total_gsm = 0
    total_weight_gm = 0
    net_paper_cost = 0

    for layer in layers:
        effective_gsm = layer["gsm"] * layer["ff"] if layer["isFlute"] else layer["gsm"]
        total_gsm += effective_gsm
        weight_gm = effective_gsm * area_sq_m
        total_weight_gm += weight_gm
        weight_kg = weight_gm / 1000
        net_paper_cost += weight_kg * layer["ratePerKg"]

    total_bs = round(total_gsm / 100, 2)
    waste_cost = (net_paper_cost * waste_percent) / 100
    gross_paper_cost = net_paper_cost + waste_cost
    conversion_cost = (total_weight_gm / 1000) * conversion_cost_per_kg
    box_mfg_cost = gross_paper_cost + conversion_cost + overhead_charges
    profit = (box_mfg_cost * profit_percent) / 100
    box_price = box_mfg_cost + profit
    tax_amount = (box_price * tax_percent) / 100
    box_price_with_tax = box_price + tax_amount

    return {
        "totalGSM": round(total_gsm, 2),
        "totalBS": total_bs,
        "totalWeightGm": round(total_weight_gm, 2),
        "netPaperCost": round(net_paper_cost, 2),
        "wasteCost": round(waste_cost, 2),
        "grossPaperCost": round(gross_paper_cost, 2),
        "conversionCost": round(conversion_cost, 2),
        "boxMfgCost": round(box_mfg_cost, 2),
        "boxPrice": round(box_price, 2),
        "boxPriceWithTax": round(box_price_with_tax, 2),
    }
