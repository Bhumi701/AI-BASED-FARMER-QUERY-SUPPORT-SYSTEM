import os
import json
import threading
import numpy as np
from PIL import Image


class DiseaseService:
    def __init__(self):
        self.feature_extractor = None
        self.classifier = None
        self.class_indices = None
        self.img_size = 128
        self.disease_info = {}
        self._loaded = False          # TF model actually in memory
        self._available = False       # trained files exist on disk
        self._lock = threading.Lock()
        self._classifier_path = None
        self._classes_path = None
        self._size_path = None

    def load(self, model_dir, disease_info_path):
        """Startup: only check files + read small JSON. No TensorFlow here."""
        self._classifier_path = os.path.join(model_dir, "disease_classifier.keras")
        self._classes_path = os.path.join(model_dir, "class_indices.json")
        self._size_path = os.path.join(model_dir, "img_size.json")

        if os.path.exists(disease_info_path):
            with open(disease_info_path) as f:
                self.disease_info = json.load(f)

        if not (os.path.exists(self._classifier_path) and os.path.exists(self._classes_path)):
            print(f"[DiseaseService] Trained model not found in {model_dir}. "
                  f"See ml/disease_detection/README.md to train it.")
            return

        self._available = True
        print("[DiseaseService] Model files found. Will load on first request.")

    def _ensure_loaded(self):
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return

            import tensorflow as tf
            from tensorflow.keras.applications.resnet50 import ResNet50

            if os.path.exists(self._size_path):
                with open(self._size_path) as f:
                    self.img_size = json.load(f)["img_size"]

            with open(self._classes_path) as f:
                self.class_indices = json.load(f)

            self.feature_extractor = ResNet50(
                weights="imagenet", include_top=False, pooling="avg",
                input_shape=(self.img_size, self.img_size, 3),
            )
            self.feature_extractor.trainable = False
            self.classifier = tf.keras.models.load_model(self._classifier_path)
            self._loaded = True
            print("[DiseaseService] Disease detection model loaded.")

    def is_ready(self):
        # True if trained files exist (health check stays light, no TF load)
        return self._available

    def _preprocess(self, image_path):
        from tensorflow.keras.applications.resnet50 import preprocess_input
        img = Image.open(image_path).convert("RGB").resize((self.img_size, self.img_size))
        arr = np.array(img, dtype=np.float32)
        arr = preprocess_input(arr)
        return np.expand_dims(arr, axis=0)

    def predict(self, image_path):
        if not self._available:
            raise RuntimeError(
                "Disease model not trained yet. See backend/ml/disease_detection/README.md"
            )

        self._ensure_loaded()

        x = self._preprocess(image_path)
        features = self.feature_extractor.predict(x, verbose=0)
        probs = self.classifier.predict(features, verbose=0)[0]

        top_idx = int(np.argmax(probs))
        confidence = round(float(probs[top_idx]) * 100, 2)
        raw_label = self.class_indices[str(top_idx)]

        info = self.disease_info.get(raw_label, self.disease_info.get("_default", {}))
        crop = info.get("crop", raw_label.split("_")[0])
        disease = info.get("disease", raw_label.replace("_", " "))

        return {
            "raw_label": raw_label,
            "crop": crop,
            "disease": disease,
            "confidence": confidence,
            "symptoms": info.get("symptoms", "Not available."),
            "treatment": info.get("treatment", "Consult a local agricultural expert."),
            "prevention": info.get("prevention", "Follow standard crop hygiene practices."),
        }


disease_service = DiseaseService()


def init_disease_service(app):
    with app.app_context():
        info_path = os.path.join(app.root_path, "data", "disease_info.json")
        disease_service.load(app.config["DISEASE_MODEL_DIR"], info_path)
