"""Train the crop / fruit / vegetable classifier used by AgriConnect AI.   (NOT run in this repo's tests: needs TensorFlow + your dataset.)

    pip install tensorflow
    python ml/train_crop_classifier.py --data path/to/dataset --epochs 8

Dataset layout (one folder per class, PlantVillage style names):
    dataset/Tomato___healthy/*.jpg   dataset/Tomato___Early_blight/*.jpg   dataset/Banana___healthy/*.jpg ...
Output:  backend/models/crop_model.tflite   backend/models/labels.json
The model takes 224x224 RGB in 0-255 (rescaling is inside the model), exactly what the browser sends.
Use only datasets whose licence allows your use, and cite them in data/README.md.
"""
import argparse
import json
import os

import tensorflow as tf

ap = argparse.ArgumentParser()
ap.add_argument("--data", required=True)
ap.add_argument("--epochs", type=int, default=8)
ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "backend", "models"))
a = ap.parse_args()

train = tf.keras.utils.image_dataset_from_directory(a.data, validation_split=0.15, subset="training", seed=1, image_size=(224, 224), batch_size=32)
val = tf.keras.utils.image_dataset_from_directory(a.data, validation_split=0.15, subset="validation", seed=1, image_size=(224, 224), batch_size=32)
names = train.class_names
aug = tf.keras.Sequential([tf.keras.layers.RandomFlip("horizontal"), tf.keras.layers.RandomRotation(0.1), tf.keras.layers.RandomZoom(0.1), tf.keras.layers.RandomBrightness(0.15)])
base = tf.keras.applications.MobileNetV2(input_shape=(224, 224, 3), include_top=False, weights="imagenet")
base.trainable = False
inp = tf.keras.Input((224, 224, 3))
x = aug(inp)
x = tf.keras.layers.Rescaling(1 / 127.5, offset=-1)(x)       # 0-255 -> [-1, 1] as MobileNetV2 expects
x = base(x, training=False)
x = tf.keras.layers.GlobalAveragePooling2D()(x)
x = tf.keras.layers.Dropout(0.25)(x)
out = tf.keras.layers.Dense(len(names), activation="softmax")(x)
model = tf.keras.Model(inp, out)
model.compile(optimizer=tf.keras.optimizers.Adam(1e-3), loss="sparse_categorical_crossentropy", metrics=["accuracy"])
model.fit(train.prefetch(tf.data.AUTOTUNE), validation_data=val.prefetch(tf.data.AUTOTUNE), epochs=a.epochs)
loss, acc = model.evaluate(val)
print(f"validation accuracy: {acc:.3f}  (report this honestly; photos taken in a field are harder than dataset photos)")

os.makedirs(a.out, exist_ok=True)
conv = tf.lite.TFLiteConverter.from_keras_model(model)
conv.optimizations = [tf.lite.Optimize.DEFAULT]
open(os.path.join(a.out, "crop_model.tflite"), "wb").write(conv.convert())
json.dump(names, open(os.path.join(a.out, "labels.json"), "w"), ensure_ascii=False)
print("saved", os.path.abspath(a.out))
