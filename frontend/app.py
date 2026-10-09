"""Fraud detection console.

Three checks behind one app:
  1. Ingredients  - YOLO, what food items are in the photo   (1 image)
  2. Spillage     - YOLO, is the order spilled               (1 image)
  3. Package      - DINOv2 hybrid, did the condition change  (2 images)

The first two are single-image detectors: they recognise what a spill or an
ingredient looks like on its own. The package check measures *change*, so it
needs the dispatch photo as well as the complaint photo.

Run from the project root:
    streamlit run frontend/app.py
"""
import sys
from collections import Counter
from pathlib import Path

import streamlit as st
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
IMAGE_TYPES = ["jpg", "jpeg", "png", "webp"]

for sub in ("ingredients_detect", "spillage_detect", "siamese"):
    p = ROOT_DIR / "backend" / sub
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

st.set_page_config(
    page_title="Fraud Detection Console",
    page_icon="check",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
    #MainMenu, footer {visibility: hidden;}
    .block-container {padding-top: 2.5rem; max-width: 1200px;}
    .verdict {
        border-radius: 12px;
        padding: 1.1rem 1.3rem;
        margin: 0.5rem 0 1.2rem 0;
        font-size: 1.25rem;
        font-weight: 700;
    }
    .v-bad  {background: rgba(239,68,68,0.14); border: 1px solid rgba(239,68,68,0.45);}
    .v-good {background: rgba(34,197,94,0.14); border: 1px solid rgba(34,197,94,0.40);}
    .v-meh  {background: rgba(148,163,184,0.14); border: 1px solid rgba(148,163,184,0.40);}
    .verdict small {
        display: block; font-size: 0.8rem; font-weight: 400;
        opacity: 0.75; margin-top: 0.35rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def verdict(kind, title, detail=""):
    css = {"bad": "v-bad", "good": "v-good", "meh": "v-meh"}[kind]
    extra = f"<small>{detail}</small>" if detail else ""
    st.markdown(f'<div class="verdict {css}">{title}{extra}</div>',
                unsafe_allow_html=True)


def missing_weights(path, train_cmd):
    st.warning(
        f"Model not found at `{path}`.\n\n"
        f"Train it, then deploy the weights:\n\n```\n{train_cmd}\n```"
    )


st.title("Fraud Detection Console")

tab_food, tab_spill, tab_pkg = st.tabs(
    ["Ingredients", "Spillage", "Package check"]
)

# ============================================================
# 1 - INGREDIENTS (single image)
# ============================================================
with tab_food:
    import yolo_core

    food_weights = yolo_core.DEFAULT_MODEL_PATH
    if not food_weights.is_file():
        missing_weights(food_weights,
                        "python backend/ingredients_detect/train.py --deploy")
    else:
        get_food_model = st.cache_resource(yolo_core.load_model)

        col_up, col_cfg = st.columns([3, 1])
        with col_up:
            food_file = st.file_uploader("Food photo", type=IMAGE_TYPES,
                                         key="food_up", label_visibility="collapsed")
        with col_cfg:
            food_conf = st.slider("Confidence", 0.05, 0.95, 0.25, 0.05, key="food_conf")

        if food_file is None:
            st.caption("Upload a photo to list the items detected in it.")
        else:
            image = Image.open(food_file).convert("RGB")
            with st.spinner("Detecting..."):
                raw, detections, original_bgr = yolo_core.run_inference(
                    get_food_model(), image, conf=food_conf, imgsz=768
                )
                annotated = yolo_core.render_annotated(raw, original_bgr, None)

            c1, c2 = st.columns(2)
            c1.image(image, caption="Original", use_container_width=True)
            c2.image(annotated, caption=f"{len(detections)} detected",
                     use_container_width=True)

            if detections:
                counts = Counter(d["class"] for d in detections)
                st.subheader("Items found")
                for name, n in counts.most_common():
                    best = max(d["confidence"] for d in detections
                               if d["class"] == name)
                    st.write(f"**{name}** - {n}  |  top confidence {best:.0%}")
            else:
                st.info("Nothing detected. Try lowering the confidence slider.")

# ============================================================
# 2 - SPILLAGE (single image)
# ============================================================
with tab_spill:
    import spill_core

    spill_weights = spill_core.DEFAULT_MODEL_PATH
    if not spill_weights.is_file():
        missing_weights(spill_weights,
                        "python backend/spillage_detect/train.py --deploy")
    else:
        get_spill_model = st.cache_resource(spill_core.load_model)

        col_up, col_cfg = st.columns([3, 1])
        with col_up:
            spill_file = st.file_uploader("Complaint photo", type=IMAGE_TYPES,
                                          key="spill_up", label_visibility="collapsed")
        with col_cfg:
            spill_conf = st.slider("Confidence", 0.05, 0.95, 0.25, 0.05,
                                   key="spill_conf")

        if spill_file is None:
            st.caption("Upload the customer's photo to check whether the order spilled.")
        else:
            image = Image.open(spill_file).convert("RGB")
            with st.spinner("Checking..."):
                raw, detections, original_bgr = spill_core.run_inference(
                    get_spill_model(), image, conf=spill_conf, imgsz=768
                )
                summary = spill_core.summarise(detections)
                annotated = spill_core.render_annotated(raw, original_bgr, None)

            if summary["spill_detected"]:
                verdict("bad", "Spill detected",
                        f"{summary['spill_regions']} spill region(s), "
                        f"top confidence {summary['spill_confidence']:.0%}")
            elif summary["verdict"] == "NO SPILL":
                verdict("good", "No spill",
                        f"Food looks intact (confidence "
                        f"{summary['neat_confidence']:.0%})")
            else:
                verdict("meh", "Inconclusive",
                        "Nothing recognised - try a lower confidence or a clearer photo.")

            c1, c2 = st.columns(2)
            c1.image(image, caption="Original", use_container_width=True)
            c2.image(annotated, caption="Detected", use_container_width=True)

            st.caption(
                "A single photo shows whether a spill exists, not who caused it. "
                "Use the package check to see if the condition changed after dispatch."
            )

# ============================================================
# 3 - PACKAGE CHECK (two images)
# ============================================================
with tab_pkg:
    import package_verifier

    try:
        pkg_cfg = st.cache_resource(package_verifier.load_config)()
    except Exception as error:  # noqa: BLE001 - surface config problems, don't crash
        pkg_cfg = None
        st.error(f"Could not load the package-verifier config: {error}")

    if pkg_cfg is not None:
        get_pkg_model = st.cache_resource(package_verifier.load_model)

        st.caption("Compare the dispatch photo against the customer's photo.")
        c1, c2 = st.columns(2)
        with c1:
            ref_file = st.file_uploader("Dispatch / reference photo",
                                        type=IMAGE_TYPES, key="pkg_ref")
            ref_img = Image.open(ref_file).convert("RGB") if ref_file else None
            if ref_img is not None:
                st.image(ref_img, use_container_width=True)
        with c2:
            cus_file = st.file_uploader("Customer / complaint photo",
                                        type=IMAGE_TYPES, key="pkg_cus")
            cus_img = Image.open(cus_file).convert("RGB") if cus_file else None
            if cus_img is not None:
                st.image(cus_img, use_container_width=True)

        if st.button("Compare", type="primary", key="pkg_go"):
            if ref_img is None or cus_img is None:
                st.warning("Upload both photos first.")
            else:
                result = None
                with st.spinner("Comparing..."):
                    try:
                        result = package_verifier.verify_package(
                            model=get_pkg_model(),
                            reference_image=ref_img,
                            customer_image=cus_img,
                            config=pkg_cfg,
                        )
                    except Exception as error:  # noqa: BLE001
                        st.error(f"Comparison failed: {error}")

                if result is not None:
                    margin = abs(result["decision_margin"])
                    strength = ("borderline" if margin < 0.15
                                else "moderate" if margin < 0.50 else "clear")
                    if result["tampering_detected"]:
                        verdict("bad", "Condition changed",
                                f"The photos differ enough to flag ({strength} margin)")
                    else:
                        verdict("good", "Condition consistent",
                                f"The photos match ({strength} margin)")

                    m1, m2, m3 = st.columns(3)
                    m1.metric("Overall similarity",
                              f"{max(0.0, min(1.0, result['global_similarity'])):.0%}")
                    m2.metric("Detail similarity",
                              f"{max(0.0, min(1.0, result['patch_similarity'])):.0%}")
                    m3.metric("Score vs threshold", f"{result['hybrid_score']:.2f}",
                              f"{result['hybrid_score'] - result['threshold']:+.2f}")
