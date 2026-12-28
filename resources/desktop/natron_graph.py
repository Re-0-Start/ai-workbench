"""Fixed graph executed by NatronRenderer in a private folder of normalized PNGs."""

import json

with open("params.json", encoding="ascii") as config:
    values = json.load(config)

plate = app.createReader("plate.png")
if values["mode"] == "merge":
    base = app.createReader("base.png")
    effect = app.createNode("net.sf.openfx.MergePlugin")
    effect.connectInput(0, base)
    effect.connectInput(1, plate)
    effect.getParam("operation").set(values["operation"])
    effect.getParam("mix").set(float(values["mix"]))
    if values["operation"] in (
        "screen",
        "multiply",
        "difference",
        "overlay",
        "soft-light",
        "grain-merge",
        "grain-extract",
    ):
        effect.getParam("screenAlpha").set(True)
elif values["mode"] == "key":
    effect = app.createNode("net.sf.openfx.ChromaKeyerPlugin")
    effect.connectInput(0, plate)
    effect.getParam("keyColor").set(*values["color"], 1.0)
    effect.getParam("acceptanceAngle").set(float(values["angle"]))
    effect.getParam("suppressionAngle").set(values["angle"] / 3.0)
    effect.getParam("keyGain").set(float(values["gain"]))
    effect.getParam("keyLift").set(float(values["lift"]))
    effect.getParam("show").set("premultiplied")
    effect.getParam("sourceAlphaHandling").set("normal")
else:
    raise ValueError("Unknown graph")

output = app.createWriter("frame.png")
output.getParam("formatType").set("input")
output.connectInput(0, effect)
