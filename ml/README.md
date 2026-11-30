# Training the crop / fruit / vegetable photo model

1. Get a labelled image dataset and arrange it as `dataset/<Crop>___<Condition>/image.jpg`
   (e.g. `Tomato___healthy`, `Tomato___Early_blight`, `Banana___healthy`). Public starting points: **PlantVillage** (leaf diseases, many crops) and
   **Fruits-360** (fruit/vegetable identification). Check each dataset's licence and add attribution to `data/README.md`.
   Note: PlantVillage is mostly *disease* photos, not nutrient-deficiency photos - for nutrient deficiency you need a deficiency dataset or your own labelled photos.
2. `pip install tensorflow` then `python ml/train_crop_classifier.py --data dataset --epochs 8`
3. Copy/keep the output in `backend/models/` (`crop_model.tflite`, `labels.json`). Install `numpy` and `tflite-runtime` (or `onnxruntime`) where the server runs.
4. Restart the app. The photo check will now say "analysed by your trained model".

Report the validation accuracy honestly; real field photos are harder than dataset photos.
