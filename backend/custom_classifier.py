"""Plug in YOUR trained crop / fruit / vegetable model here.

Train it with  ml/train_crop_classifier.py  (see ml/README.md), which writes
    backend/models/crop_model.tflite   (or crop_model.onnx)   and   backend/models/labels.json

predict() returns None when no model file exists, so the server falls back to Claude vision / the colour heuristic.
The browser sends the photo resized to 224x224 RGB as raw bytes (`pixels`), so no image library is needed here.
Requires numpy + (tflite_runtime | tensorflow | onnxruntime) - compiled packages, not listed in requirements.txt.

Class names in labels.json should look like   Tomato___Early_blight   /   Banana___healthy   /   Apple___Nitrogen_deficiency
(PlantVillage style  <Crop>___<Condition>).  map_condition() turns the condition part into one of our labels.
"""
import json
import os

_DIR = os.path.join(os.path.dirname(__file__), "models")
_model = None


def map_condition(cond):
    c = cond.lower().replace("_", " ")
    if "healthy" in c or "fresh" in c:
        return "healthy"
    if "nitrogen" in c:
        return "nitrogen_deficiency"
    if "phosph" in c:
        return "phosphorus_deficiency"
    if "potass" in c or "scorch" in c:
        return "potassium_deficiency"
    if any(k in c for k in ("iron", "zinc", "magnes", "chloros", "micronutrient")):
        return "micronutrient_deficiency"
    return "fungal_blight"          # blight, spot, mold, rust, mildew, scab, rot, virus... -> ask an expert before spraying


def split_class(name):
    crop, _, cond = name.partition("___")
    return (crop.replace("_", " ").strip(), cond or "healthy")


def _load():
    global _model
    if _model is not None:
        return _model
    labels_path = os.path.join(_DIR, "labels.json")
    if not os.path.exists(labels_path):
        _model = False
        return _model
    labels = json.load(open(labels_path, encoding="utf-8"))
    tfl, onx = os.path.join(_DIR, "crop_model.tflite"), os.path.join(_DIR, "crop_model.onnx")
    if os.path.exists(tfl):
        try:
            from tflite_runtime.interpreter import Interpreter
        except ImportError:
            from tensorflow.lite.python.interpreter import Interpreter
        it = Interpreter(model_path=tfl)
        it.allocate_tensors()
        _model = ("tflite", it, labels)
    elif os.path.exists(onx):
        import onnxruntime as ort
        _model = ("onnx", ort.InferenceSession(onx), labels)
    else:
        _model = False
    return _model


def predict(image_bytes, pixels_224_rgb=None):
    m = _load()
    if not m or not pixels_224_rgb or len(pixels_224_rgb) != 224 * 224 * 3:
        return None
    import numpy as np
    kind, rt, labels = m
    x = np.frombuffer(pixels_224_rgb, np.uint8).reshape(1, 224, 224, 3).astype(np.float32)   # model contains its own rescaling layer (0-255 in)
    if kind == "tflite":
        i, o = rt.get_input_details()[0], rt.get_output_details()[0]
        rt.set_tensor(i["index"], x.astype(i["dtype"]))
        rt.invoke()
        p = rt.get_tensor(o["index"])[0]
    else:
        p = rt.run(None, {rt.get_inputs()[0].name: x})[0][0]
    k = int(np.argmax(p))
    crop, cond = split_class(labels[k])
    return {"crop": crop, "label": map_condition(cond), "confidence": float(p[k])}
