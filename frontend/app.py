"""
Combined Streamlit frontend for the fraud-detection project.

Hosts all four models behind one app:
  - Food Vision AI      (YOLOv11 object detection, backend/ingredients_detect)
  - Spill Check         (YOLOv11 neat/spill detector, backend/spillage_detect)
  - Foreign Object Check (YOLOv11 safe_food/insect/foreign_object, backend/foreign_object_detect)
  - DeliveryGuard AI     (DINOv2 package-tamper verifier, backend/siamese)

Run from the project root:
    streamlit run frontend/app.py
"""
import sys
import time
import io
from pathlib import Path
from collections import Counter

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from PIL import Image

# ─── Make backend packages importable ───────────────────────────
ROOT_DIR = Path(__file__).resolve().parent.parent
YOLO_DIR = ROOT_DIR / "backend" / "ingredients_detect"
SPILL_DIR = ROOT_DIR / "backend" / "spillage_detect"
FOREIGN_DIR = ROOT_DIR / "backend" / "foreign_object_detect"
SIAMESE_DIR = ROOT_DIR / "backend" / "siamese"

for p in (YOLO_DIR, SPILL_DIR, FOREIGN_DIR, SIAMESE_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from yolo_core import load_model as load_yolo_model, run_inference, render_annotated  # noqa: E402
import spill_core  # noqa: E402
import foreign_core  # noqa: E402
from package_verifier import (  # noqa: E402
    load_model as load_siamese_model,
    load_config as load_siamese_config,
    load_image as load_siamese_image,
    verify_package,
)

# ─── Page config ─────────────────────────────────────────────────
st.set_page_config(
    page_title="Fraud Detection Console",
    page_icon="🛰️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    #MainMenu {visibility: hidden;}
    footer {visibility: hidden;}
    .block-container {padding-top: 2rem; max-width: 1400px;}
    .app-hero {
        text-align: center;
        padding: 1.5rem 1rem 2rem 1rem;
    }
    .app-hero h1 {
        font-size: 2.6rem;
        font-weight: 800;
        margin-bottom: 0.25rem;
        background: linear-gradient(135deg, #ff4b6e 0%, #ba4bff 40%, #4b9eff 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        background-clip: text;
    }
    .app-hero p {
        color: rgba(255,255,255,0.55);
        font-size: 1rem;
    }
    .metric-card {
        background: rgba(127,127,127,0.08);
        border: 1px solid rgba(127,127,127,0.18);
        border-radius: 16px;
        padding: 1.1rem;
        text-align: center;
    }
    .metric-value {
        font-size: 2.2rem;
        font-weight: 700;
    }
    .metric-label {
        font-size: 0.8rem;
        opacity: 0.65;
        text-transform: uppercase;
        letter-spacing: 1.5px;
        margin-top: 0.25rem;
    }
    .chip {
        display: inline-block;
        padding: 0.4rem 0.9rem;
        margin: 0.2rem;
        background: rgba(255, 75, 110, 0.14);
        border: 1px solid rgba(255, 75, 110, 0.3);
        border-radius: 50px;
        font-size: 0.85rem;
    }
    .verdict-safe, .verdict-danger {
        border-radius: 18px;
        padding: 1.4rem 1.6rem;
        margin: 0.75rem 0 1.25rem 0;
    }
    .verdict-safe {
        background: rgba(34,197,94,0.12);
        border: 1px solid rgba(34,197,94,0.35);
    }
    .verdict-danger {
        background: rgba(239,68,68,0.12);
        border: 1px solid rgba(239,68,68,0.35);
    }
    .verdict-label {
        font-size: 0.75rem;
        letter-spacing: 1.5px;
        opacity: 0.7;
        text-transform: uppercase;
    }
    .verdict-title {
        font-size: 1.4rem;
        font-weight: 700;
        margin: 0.3rem 0;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <div class="app-hero">
        <h1>🛰️ Fraud Detection Console</h1>
        <p>One place to run food detection, spill and contamination checks, and delivery-package tamper verification.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

with st.sidebar:
    st.markdown("### 🧭 Models")
    st.caption("Pick a tab to switch between the models. Each keeps its own settings and results.")
    st.divider()
    st.markdown(
        """
        **🍱 Food Vision AI**
        YOLOv11 object detector — counts and labels food items in an image.

        **💧 Spill Check**
        YOLOv11 detector — says whether a single complaint photo shows a
        spilled order. One image is enough; no reference photo needed.

        **🪳 Foreign Object Check**
        YOLOv11 detector — finds insects or foreign objects (hair, plastic,
        stones) in a single complaint photo.

        **🛡️ DeliveryGuard AI**
        DINOv2 verifier — compares a reference vs. customer package
        photo and flags likely tampering/condition change.
        """
    )
    st.divider()
    st.caption("Built with Streamlit · Ultralytics YOLOv11 · DINOv2")

tab_yolo, tab_spill, tab_foreign, tab_siamese = st.tabs([
    "🍱 Food Detection (YOLO)",
    "💧 Spill Check (YOLO)",
    "🪳 Foreign Object Check (YOLO)",
    "🛡️ Package Verification (Siamese)",
])

# ============================================================
# TAB 1 — YOLO FOOD DETECTION
# ============================================================
with tab_yolo:
    load_yolo_model_cached = st.cache_resource(load_yolo_model)

    try:
        yolo_model = load_yolo_model_cached()
    except Exception as e:
        st.error(
            f"⚠️ Could not load YOLO model from `{YOLO_DIR / 'best.pt'}`. "
            f"Make sure `best.pt` exists in `backend/ingredients_detect/`.\n\nError: {e}"
        )
        st.stop()

    settings_col, upload_col = st.columns([1, 2])

    with settings_col:
        st.markdown("#### ⚙️ Detection Settings")
        conf_threshold = st.slider(
            "Confidence Threshold", 0.10, 0.95, 0.25, 0.05,
            help="Higher = fewer but more confident detections",
            key="yolo_conf",
        )
        iou_threshold = st.slider(
            "IoU Threshold (NMS)", 0.10, 0.95, 0.45, 0.05,
            help="Lower = more aggressive duplicate removal",
            key="yolo_iou",
        )
        imgsz = st.select_slider(
            "Inference Resolution",
            options=[416, 512, 640, 768, 896, 1024],
            value=768,
            key="yolo_imgsz",
        )

    with upload_col:
        st.markdown("#### 📤 Upload Image")
        uploaded_file = st.file_uploader(
            "Drag and drop or click to browse",
            type=["jpg", "jpeg", "png", "webp"],
            label_visibility="collapsed",
            key="yolo_upload",
        )

    if uploaded_file is None:
        st.info("Upload a food image to run detection.")
    else:
        image = Image.open(uploaded_file).convert("RGB")

        file_key = (
            f"{uploaded_file.name}_{uploaded_file.size}_"
            f"{conf_threshold}_{iou_threshold}_{imgsz}"
        )
        if st.session_state.get("yolo_file_key") != file_key:
            with st.spinner("🔍 Analyzing image..."):
                start = time.time()
                raw_result, detections, original_bgr = run_inference(
                    yolo_model, image,
                    conf=conf_threshold, iou=iou_threshold, imgsz=imgsz,
                )
                inference_time = (time.time() - start) * 1000

            st.session_state.yolo_file_key = file_key
            st.session_state.yolo_raw_result = raw_result
            st.session_state.yolo_detections = detections
            st.session_state.yolo_original_bgr = original_bgr
            st.session_state.yolo_inference_time = inference_time
        else:
            raw_result = st.session_state.yolo_raw_result
            detections = st.session_state.yolo_detections
            original_bgr = st.session_state.yolo_original_bgr
            inference_time = st.session_state.yolo_inference_time

        if len(detections) > 0:
            all_classes = sorted(set(d["class"] for d in detections))
            class_counts_all = Counter(d["class"] for d in detections)

            selected = st.multiselect(
                "Filter detected classes",
                options=all_classes,
                default=[],
                format_func=lambda x: f"{x} ({class_counts_all[x]})",
                placeholder="Showing all detections — pick items to focus on specific ones",
                key="yolo_filter",
            )
            selected_set = set(selected) if selected else None
            display_detections = (
                detections if not selected_set
                else [d for d in detections if d["class"] in selected_set]
            )
            annotated_img = render_annotated(raw_result, original_bgr, selected_set)
        else:
            selected_set, selected = None, []
            display_detections = []
            annotated_img = render_annotated(raw_result, original_bgr, None)

        img_col1, img_col2 = st.columns(2, gap="large")
        with img_col1:
            st.markdown("##### 🖼️ Original")
            st.image(image, use_container_width=True)
        with img_col2:
            filter_label = "all detections" if not selected_set else f"filtered: {', '.join(selected)}"
            st.markdown(
                f"##### 🎯 Detected &nbsp;·&nbsp; "
                f"<span style='font-size:0.8rem;opacity:0.6;'>{inference_time:.0f}ms · "
                f"{filter_label} · {len(display_detections)} object(s)</span>",
                unsafe_allow_html=True,
            )
            st.image(annotated_img, use_container_width=True)

        if len(display_detections) > 0:
            st.markdown("---")
            class_counts = Counter([d["class"] for d in display_detections])
            total_objects = len(display_detections)
            unique_classes = len(class_counts)
            avg_confidence = np.mean([d["confidence"] for d in display_detections])

            m1, m2, m3, m4 = st.columns(4)
            for col, value, label in (
                (m1, total_objects, "Total Items"),
                (m2, unique_classes, "Unique Types"),
                (m3, f"{avg_confidence:.0%}", "Avg Confidence"),
                (m4, f"{inference_time:.0f}ms", "Inference Time"),
            ):
                with col:
                    st.markdown(
                        f'<div class="metric-card"><div class="metric-value">{value}</div>'
                        f'<div class="metric-label">{label}</div></div>',
                        unsafe_allow_html=True,
                    )

            st.markdown("<br/>", unsafe_allow_html=True)
            sorted_counts = sorted(class_counts.items(), key=lambda x: -x[1])
            chips_html = "".join(
                f'<span class="chip">{name}<span style="opacity:0.6;"> · {count}</span></span>'
                for name, count in sorted_counts
            )
            st.markdown(chips_html, unsafe_allow_html=True)
            st.markdown("<br/>", unsafe_allow_html=True)

            chart_col, table_col = st.columns(2, gap="large")
            with chart_col:
                st.markdown("##### 📊 Item Distribution")
                chart_data = pd.DataFrame(sorted_counts, columns=["Item", "Count"])
                fig = go.Figure()
                fig.add_trace(go.Bar(
                    y=chart_data["Item"], x=chart_data["Count"], orientation="h",
                    marker=dict(
                        color=chart_data["Count"],
                        colorscale=[[0, "#4b9eff"], [0.5, "#ba4bff"], [1, "#ff4b6e"]],
                    ),
                    text=chart_data["Count"], textposition="outside",
                ))
                fig.update_layout(
                    plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
                    margin=dict(l=0, r=40, t=20, b=20),
                    height=max(300, len(sorted_counts) * 40),
                    yaxis=dict(autorange="reversed"), showlegend=False,
                )
                st.plotly_chart(fig, use_container_width=True)

            with table_col:
                st.markdown("##### 📋 Detection Details")
                df = pd.DataFrame([
                    {"Item": d["class"], "Confidence": d["confidence"]}
                    for d in sorted(display_detections, key=lambda x: -x["confidence"])
                ])
                st.dataframe(
                    df, use_container_width=True, height=max(300, len(sorted_counts) * 40),
                    column_config={
                        "Confidence": st.column_config.ProgressColumn(
                            "Confidence", min_value=0, max_value=1, format="%.0f%%",
                        ),
                    },
                    hide_index=True,
                )

            st.markdown("<br/>", unsafe_allow_html=True)
            dl_col1, dl_col2, _ = st.columns([1, 1, 2])
            with dl_col1:
                annotated_pil = Image.fromarray(annotated_img)
                buf = io.BytesIO()
                annotated_pil.save(buf, format="PNG")
                st.download_button(
                    "💾 Download Annotated Image", data=buf.getvalue(),
                    file_name=f"detected_{uploaded_file.name.rsplit('.', 1)[0]}.png",
                    mime="image/png", use_container_width=True,
                )
            with dl_col2:
                st.download_button(
                    "📄 Download Detection Data", data=df.to_csv(index=False),
                    file_name=f"detections_{uploaded_file.name.rsplit('.', 1)[0]}.csv",
                    mime="text/csv", use_container_width=True,
                )
        elif len(detections) > 0:
            st.warning("Filter matched no detections — clear or change the filter above.")
        else:
            st.warning("No detections at current threshold. Try lowering confidence in the settings panel.")

# ============================================================
# TAB 2 — SPILL CHECK (single image)
# ============================================================
with tab_spill:
    spill_weights = spill_core.DEFAULT_MODEL_PATH

    if not spill_weights.is_file():
        # The model may not be trained yet; show how to produce it rather than
        # letting the whole app fall over.
        st.warning(
            f"Spill model not found at `{spill_weights}`.\n\n"
            "Train and deploy it first:\n\n"
            "```\n"
            "python backend/spillage_detect/dataset_tools/prepare_dataset.py\n"
            "python backend/spillage_detect/train.py --deploy\n"
            "```"
        )
    else:
        load_spill_model_cached = st.cache_resource(spill_core.load_model)

        try:
            spill_model = load_spill_model_cached()
        except Exception as e:
            st.error(f"⚠️ Could not load the spill model.\n\nError: {e}")
            st.stop()

        spill_settings_col, spill_upload_col = st.columns([1, 2])

        with spill_settings_col:
            st.markdown("#### ⚙️ Detection Settings")
            spill_conf = st.slider(
                "Confidence Threshold", 0.05, 0.95, 0.25, 0.05,
                help="Lower this if an obvious spill is not being picked up",
                key="spill_conf",
            )
            spill_iou = st.slider(
                "IoU Threshold (NMS)", 0.10, 0.95, 0.45, 0.05,
                key="spill_iou",
            )
            spill_imgsz = st.select_slider(
                "Inference Resolution",
                options=[416, 512, 640, 768, 896, 1024],
                value=768,
                key="spill_imgsz",
            )

        with spill_upload_col:
            st.markdown("#### 📤 Upload Complaint Photo")
            spill_file = st.file_uploader(
                "Drag and drop or click to browse",
                type=["jpg", "jpeg", "png", "webp"],
                label_visibility="collapsed",
                key="spill_upload",
            )

        if spill_file is None:
            st.info(
                "Upload the customer's photo to check whether the order spilled. "
                "Only one image is needed — unlike the package check, this model "
                "recognises a spill on its own."
            )
        else:
            spill_image = Image.open(spill_file).convert("RGB")

            spill_key = (
                f"{spill_file.name}_{spill_file.size}_"
                f"{spill_conf}_{spill_iou}_{spill_imgsz}"
            )
            if st.session_state.get("spill_file_key") != spill_key:
                with st.spinner("💧 Checking for spillage..."):
                    start = time.time()
                    spill_raw, spill_dets, spill_bgr = spill_core.run_inference(
                        spill_model, spill_image,
                        conf=spill_conf, iou=spill_iou, imgsz=spill_imgsz,
                    )
                    spill_ms = (time.time() - start) * 1000

                st.session_state.spill_file_key = spill_key
                st.session_state.spill_raw = spill_raw
                st.session_state.spill_dets = spill_dets
                st.session_state.spill_bgr = spill_bgr
                st.session_state.spill_ms = spill_ms
            else:
                spill_raw = st.session_state.spill_raw
                spill_dets = st.session_state.spill_dets
                spill_bgr = st.session_state.spill_bgr
                spill_ms = st.session_state.spill_ms

            summary = spill_core.summarise(spill_dets)
            spill_annotated = spill_core.render_annotated(spill_raw, spill_bgr, None)

            st.markdown("#### 🧪 Result")
            if summary["spill_detected"]:
                st.markdown(
                    f"""
                    <div class="verdict-danger">
                        <div class="verdict-label">AI VERDICT</div>
                        <div class="verdict-title">⚠ Spill Detected</div>
                        <div>The photo shows spilled food in
                        {summary['spill_regions']} region(s), with a top confidence
                        of {summary['spill_confidence']:.0%}. This supports the
                        customer's complaint.</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            elif summary["verdict"] == "NO SPILL":
                st.markdown(
                    f"""
                    <div class="verdict-safe">
                        <div class="verdict-label">AI VERDICT</div>
                        <div class="verdict-title">✓ No Spill Detected</div>
                        <div>The food appears intact (confidence
                        {summary['neat_confidence']:.0%}). The photo does not by
                        itself support a spillage complaint.</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            else:
                st.warning(
                    "**Inconclusive.** Nothing was recognised at this threshold — "
                    "try lowering the confidence slider, or ask for a clearer photo."
                )

            img_col1, img_col2 = st.columns(2, gap="large")
            with img_col1:
                st.markdown("##### 🖼️ Original")
                st.image(spill_image, use_container_width=True)
            with img_col2:
                st.markdown(
                    f"##### 🎯 Detected &nbsp;·&nbsp; "
                    f"<span style='font-size:0.8rem;opacity:0.6;'>{spill_ms:.0f}ms · "
                    f"{len(spill_dets)} region(s)</span>",
                    unsafe_allow_html=True,
                )
                st.image(spill_annotated, use_container_width=True)

            if spill_dets:
                st.markdown("---")
                m1, m2, m3, m4 = st.columns(4)
                for col, value, label in (
                    (m1, summary["spill_regions"], "Spill Regions"),
                    (m2, summary["neat_regions"], "Neat Regions"),
                    (m3, f"{summary['spill_confidence']:.0%}", "Spill Confidence"),
                    (m4, f"{spill_ms:.0f}ms", "Inference Time"),
                ):
                    with col:
                        st.markdown(
                            f'<div class="metric-card"><div class="metric-value">{value}</div>'
                            f'<div class="metric-label">{label}</div></div>',
                            unsafe_allow_html=True,
                        )

                st.markdown("<br/>", unsafe_allow_html=True)
                chips_html = "".join(
                    f'<span class="chip">{d["class"]}'
                    f'<span style="opacity:0.6;"> · {d["confidence"]:.0%}</span></span>'
                    for d in sorted(spill_dets, key=lambda x: -x["confidence"])
                )
                st.markdown(chips_html, unsafe_allow_html=True)

            st.caption(
                "A single photo shows whether a spill exists, not who caused it. "
                "Use the package check to see whether the condition changed after "
                "dispatch."
            )

# ============================================================
# TAB 3 — FOREIGN OBJECT CHECK
# ============================================================
with tab_foreign:
    foreign_weights = foreign_core.DEFAULT_MODEL_PATH

    if not foreign_weights.is_file():
        # The model may not be trained yet; show how to produce it rather than
        # letting the whole app fall over.
        st.warning(
            f"Foreign-object model not found at `{foreign_weights}`.\n\n"
            "Train and deploy it first:\n\n"
            "```\n"
            "python backend/foreign_object_detect/dataset_tools/prepare_dataset.py\n"
            "python backend/foreign_object_detect/train.py --deploy\n"
            "```"
        )
    else:
        load_foreign_model_cached = st.cache_resource(foreign_core.load_model)

        try:
            foreign_model = load_foreign_model_cached()
        except Exception as e:
            st.error(f"⚠️ Could not load the foreign-object model.\n\nError: {e}")
            st.stop()

        foreign_settings_col, foreign_upload_col = st.columns([1, 2])

        with foreign_settings_col:
            st.markdown("#### ⚙️ Detection Settings")
            foreign_conf = st.slider(
                "Confidence Threshold", 0.05, 0.95, 0.25, 0.05,
                help="Lower this if an obvious insect or object is not being picked up",
                key="foreign_conf",
            )
            foreign_iou = st.slider(
                "IoU Threshold (NMS)", 0.10, 0.95, 0.45, 0.05,
                key="foreign_iou",
            )
            foreign_imgsz = st.select_slider(
                "Inference Resolution",
                options=[416, 512, 640, 768, 896, 1024],
                value=768,
                key="foreign_imgsz",
            )

        with foreign_upload_col:
            st.markdown("#### 📤 Upload Complaint Photo")
            foreign_file = st.file_uploader(
                "Drag and drop or click to browse",
                type=["jpg", "jpeg", "png", "webp"],
                label_visibility="collapsed",
                key="foreign_upload",
            )

        if foreign_file is None:
            st.info(
                "Upload the customer's photo to check it for insects or foreign "
                "objects. Only one image is needed."
            )
        else:
            foreign_image = Image.open(foreign_file).convert("RGB")

            foreign_key = (
                f"{foreign_file.name}_{foreign_file.size}_"
                f"{foreign_conf}_{foreign_iou}_{foreign_imgsz}"
            )
            if st.session_state.get("foreign_file_key") != foreign_key:
                with st.spinner("🪳 Checking for foreign objects..."):
                    start = time.time()
                    foreign_raw, foreign_dets, foreign_bgr = foreign_core.run_inference(
                        foreign_model, foreign_image,
                        conf=foreign_conf, iou=foreign_iou, imgsz=foreign_imgsz,
                    )
                    foreign_ms = (time.time() - start) * 1000

                st.session_state.foreign_file_key = foreign_key
                st.session_state.foreign_raw = foreign_raw
                st.session_state.foreign_dets = foreign_dets
                st.session_state.foreign_bgr = foreign_bgr
                st.session_state.foreign_ms = foreign_ms
            else:
                foreign_raw = st.session_state.foreign_raw
                foreign_dets = st.session_state.foreign_dets
                foreign_bgr = st.session_state.foreign_bgr
                foreign_ms = st.session_state.foreign_ms

            summary = foreign_core.summarise(foreign_dets)
            foreign_annotated = foreign_core.render_annotated(foreign_raw, foreign_bgr, None)

            st.markdown("#### 🧪 Result")
            if summary["contaminated"]:
                found = []
                if summary["insect_regions"]:
                    found.append(f"{summary['insect_regions']} insect(s)")
                if summary["foreign_object_regions"]:
                    found.append(f"{summary['foreign_object_regions']} foreign object(s)")
                st.markdown(
                    f"""
                    <div class="verdict-danger">
                        <div class="verdict-label">AI VERDICT</div>
                        <div class="verdict-title">⚠ Contamination Detected</div>
                        <div>The photo shows {' and '.join(found)}, with a top
                        confidence of {summary['contaminant_confidence']:.0%}. This
                        supports the customer's complaint.</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            elif summary["verdict"] == "SAFE":
                st.markdown(
                    f"""
                    <div class="verdict-safe">
                        <div class="verdict-label">AI VERDICT</div>
                        <div class="verdict-title">✓ No Foreign Object Detected</div>
                        <div>The food appears clean (confidence
                        {summary['safe_confidence']:.0%}). The photo does not by
                        itself support a contamination complaint.</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            else:
                st.warning(
                    "**Inconclusive.** Nothing was recognised at this threshold — "
                    "try lowering the confidence slider, or ask for a clearer photo."
                )

            img_col1, img_col2 = st.columns(2, gap="large")
            with img_col1:
                st.markdown("##### 🖼️ Original")
                st.image(foreign_image, use_container_width=True)
            with img_col2:
                st.markdown(
                    f"##### 🎯 Detected &nbsp;·&nbsp; "
                    f"<span style='font-size:0.8rem;opacity:0.6;'>{foreign_ms:.0f}ms · "
                    f"{len(foreign_dets)} region(s)</span>",
                    unsafe_allow_html=True,
                )
                st.image(foreign_annotated, use_container_width=True)

            if foreign_dets:
                st.markdown("---")
                m1, m2, m3, m4 = st.columns(4)
                for col, value, label in (
                    (m1, summary["insect_regions"], "Insects"),
                    (m2, summary["foreign_object_regions"], "Foreign Objects"),
                    (m3, f"{summary['contaminant_confidence']:.0%}", "Top Confidence"),
                    (m4, f"{foreign_ms:.0f}ms", "Inference Time"),
                ):
                    with col:
                        st.markdown(
                            f'<div class="metric-card"><div class="metric-value">{value}</div>'
                            f'<div class="metric-label">{label}</div></div>',
                            unsafe_allow_html=True,
                        )

                st.markdown("<br/>", unsafe_allow_html=True)
                chips_html = "".join(
                    f'<span class="chip">{d["class"]}'
                    f'<span style="opacity:0.6;"> · {d["confidence"]:.0%}</span></span>'
                    for d in sorted(foreign_dets, key=lambda x: -x["confidence"])
                )
                st.markdown(chips_html, unsafe_allow_html=True)

            st.caption(
                "Small objects such as a single hair are the hardest case. If the "
                "verdict looks wrong, try a higher inference resolution or a "
                "closer photo."
            )

# ============================================================
# TAB 4 — SIAMESE PACKAGE VERIFICATION
# ============================================================
with tab_siamese:
    get_siamese_model = st.cache_resource(load_siamese_model)
    get_siamese_config = st.cache_resource(load_siamese_config)

    def similarity_percent(score):
        return max(0.0, min(100.0, score * 100.0))

    def get_margin_status(probability, threshold):
        # Both are probabilities, so the margin is in percentage points.
        absolute_margin = abs(probability - threshold)
        if absolute_margin < 0.10:
            return "Borderline", "Decision is close to the learned threshold."
        elif absolute_margin < 0.30:
            return "Moderate", "Model shows a moderate separation from the threshold."
        return "Strong", "Model score is clearly separated from the threshold."

    try:
        siamese_config = get_siamese_config()
    except Exception as error:
        # An old-format or missing config is expected until the verifier is
        # refitted; explain how instead of failing the whole tab silently.
        st.warning(
            f"The package verifier is not ready.\n\n{error}\n\n"
            "Refit it from the project root:\n\n"
            "```\n"
            "python backend/siamese/step1_metadata.py\n"
            "python backend/siamese/step2_pairs.py\n"
            "python backend/siamese/step3_features.py\n"
            "python backend/siamese/step4_scores.py\n"
            "python backend/siamese/step5_fit.py\n"
            "```"
        )
        st.stop()

    info_col, case_col = st.columns([1, 2])
    with info_col:
        st.markdown("#### ⚙️ Deployment Model")
        st.caption(f"{siamese_config['model']} · {siamese_config['image_size']}px · "
                   f"validated on {siamese_config['cv']['orders']} unseen orders")
        c1, c2, c3 = st.columns(3)
        c1.metric("CV AUC", f"{siamese_config['cv']['auc']:.2f}")
        c2.metric("Changes Caught", f"{siamese_config['cv']['changed_recall']:.0%}")
        c3.metric("Threshold", f"{siamese_config['threshold']:.2f}")

    with case_col:
        st.markdown("#### 🧾 Case Information")
        cc1, cc2, cc3 = st.columns([1.5, 1, 1])
        order_id = cc1.text_input("Order ID", placeholder="e.g. O011", key="siamese_order_id")
        complaint_type = cc2.selectbox(
            "Complaint Type",
            ["Package Tampering", "Package Damage", "Seal Broken", "Leakage", "Other"],
            key="siamese_complaint_type",
        )
        review_mode = cc3.selectbox("Review Mode", ["AI Assisted", "Manual Review"], key="siamese_review_mode")

    st.markdown("#### 📸 Visual Evidence")
    upload_col1, upload_col2 = st.columns(2)
    with upload_col1:
        st.caption("📦 Restaurant / Reference Image")
        reference_file = st.file_uploader(
            "Reference image", type=["jpg", "jpeg", "png", "webp"],
            key="siamese_reference", label_visibility="collapsed",
        )
        reference_image = load_siamese_image(reference_file) if reference_file else None
        if reference_image is not None:
            st.image(reference_image, use_container_width=True)

    with upload_col2:
        st.caption("📷 Customer / Complaint Image")
        customer_file = st.file_uploader(
            "Customer image", type=["jpg", "jpeg", "png", "webp"],
            key="siamese_customer", label_visibility="collapsed",
        )
        customer_image = load_siamese_image(customer_file) if customer_file else None
        if customer_image is not None:
            st.image(customer_image, use_container_width=True)

    st.markdown("<br>", unsafe_allow_html=True)
    analyze_clicked = st.button("🔍 Analyze Package Integrity", type="primary", key="siamese_analyze")

    if analyze_clicked:
        if not order_id.strip():
            st.warning("Enter an Order ID before running verification.")
            st.stop()
        if reference_image is None:
            st.warning("Upload the restaurant/reference image.")
            st.stop()
        if customer_image is None:
            st.warning("Upload the customer/complaint image.")
            st.stop()

        try:
            with st.status("Running AI package verification...", expanded=True) as status:
                st.write("Loading DINOv2 visual intelligence...")
                model = get_siamese_model()
                config = get_siamese_config()

                st.write("Comparing global and local package regions...")
                result = verify_package(
                    model=model,
                    reference_image=reference_image,
                    customer_image=customer_image,
                    config=config,
                )

                status.update(label="Verification complete", state="complete", expanded=False)
        except Exception as error:
            st.error(f"Verification failed: {error}")
            st.stop()

        st.markdown("#### 🧪 Verification Result")
        if result["tampering_detected"]:
            st.markdown(
                f"""
                <div class="verdict-danger">
                    <div class="verdict-label">ORDER {order_id.upper()} • AI VERDICT</div>
                    <div class="verdict-title">⚠ Package Condition Changed</div>
                    <div>The customer image shows sufficient visual difference from the
                    reference package to be flagged for possible tampering, damage, or
                    package-condition change.</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                f"""
                <div class="verdict-safe">
                    <div class="verdict-label">ORDER {order_id.upper()} • AI VERDICT</div>
                    <div class="verdict-title">✓ Package Condition Appears Consistent</div>
                    <div>The visual evidence is consistent with the package being in a
                    similar condition across the reference and customer images.</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        m1, m2, m3, m4 = st.columns(4)
        for col, value, label in (
            (m1, f"{similarity_percent(result['global_similarity']):.1f}%", "Global Similarity"),
            (m2, f"{similarity_percent(result['patch_similarity']):.1f}%", "Local Similarity"),
            (m3, f"{similarity_percent(result['patch_worst']):.1f}%", "Worst-Region Similarity"),
            (m4, f"{result['same_probability']:.0%}", "P(Same Condition)"),
        ):
            with col:
                st.markdown(
                    f'<div class="metric-card"><div class="metric-value" style="font-size:1.6rem;">{value}</div>'
                    f'<div class="metric-label">{label}</div></div>',
                    unsafe_allow_html=True,
                )

        st.markdown("<br/>", unsafe_allow_html=True)
        margin_status, margin_description = get_margin_status(
            result["same_probability"], result["threshold"])
        gauge_col1, gauge_col2 = st.columns([2, 1])
        with gauge_col1:
            difference = result["decision_margin"]
            if difference >= 0:
                st.success(f"P(same) is {difference:.0%} above the {result['threshold']:.0%} "
                           f"threshold → Same Condition")
            else:
                st.error(f"P(same) is {abs(difference):.0%} below the {result['threshold']:.0%} "
                         f"threshold → Condition Changed")
        with gauge_col2:
            st.metric("Boundary Separation", margin_status, f"{abs(result['decision_margin']):.2f}")
        st.caption(margin_description)

        if result["tampering_detected"]:
            st.warning(
                "**Escalate for complaint review.** Visual evidence indicates a "
                "package-condition change. Combine with order details, complaint "
                "text, food verification, and customer history before the final decision."
            )
        else:
            st.info(
                "**No strong package-condition change detected.** Package integrity "
                "alone does not strongly support the complaint. Continue evaluating "
                "the remaining complaint evidence."
            )

        with st.expander("🧠 Technical Model Diagnostics"):
            d1, d2 = st.columns(2)
            with d1:
                st.markdown("##### Raw Scores")
                st.write({
                    "Global cosine similarity": round(result["global_similarity"], 6),
                    "Patch similarity": round(result["patch_similarity"], 6),
                    "Worst-region similarity": round(result["patch_worst"], 6),
                    "P(same condition)": round(result["same_probability"], 6),
                    "Threshold": round(result["threshold"], 6),
                })
            with d2:
                st.markdown("##### Pull on the decision (log-odds)")
                st.caption("Positive pushes toward 'same condition', negative toward 'changed'.")
                st.write({name: round(value, 3)
                          for name, value in result["contributions"].items()})
                st.write({
                    "Model": f"{siamese_config['model']} @ {siamese_config['image_size']}px",
                    "Decision rule": siamese_config["decision_rule"],
                })

        with st.expander("📋 Case Summary"):
            st.json({
                "Order ID": order_id.upper(),
                "Complaint Type": complaint_type,
                "Review Mode": review_mode,
                "Package Decision": result["decision"],
                "Possible Tampering": "Yes" if result["tampering_detected"] else "No",
            })
    else:
        st.caption("Upload both package images and click **Analyze Package Integrity** to begin verification.")
