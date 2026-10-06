import time
import streamlit as st
from PIL import Image
from package_verifier import (
    load_model,
    load_config,
    verify_package,
)

# ============================================================
# PAGE CONFIG
# ============================================================
st.set_page_config(
    page_title="DeliveryGuard AI",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ============================================================
# CUSTOM CSS (improved)
# ============================================================
st.markdown(
    """
    <style>
    /* -----------------------------------------------------
       APP BACKGROUND
    ----------------------------------------------------- */
    .stApp {
        background:
            radial-gradient(circle at 15% 0%, rgba(37, 99, 235, 0.16), transparent 40%),
            radial-gradient(circle at 85% 10%, rgba(14, 165, 233, 0.12), transparent 35%),
            radial-gradient(circle at 50% 100%, rgba(99, 102, 241, 0.08), transparent 45%),
            #060d1a;
        color: #f1f5f9;
    }

    /* -----------------------------------------------------
       SIDEBAR
    ----------------------------------------------------- */
    section[data-testid="stSidebar"] {
        background: linear-gradient(180deg, #0a1526 0%, #081020 100%);
        border-right: 1px solid rgba(255,255,255,0.06);
    }
    section[data-testid="stSidebar"] * {
        color: #e2e8f0;
    }
    section[data-testid="stSidebar"] hr {
        border-color: rgba(148,163,184,0.12);
        margin: 1.1rem 0;
    }

    /* -----------------------------------------------------
       LAYOUT
    ----------------------------------------------------- */
    .block-container {
        padding-top: 2rem;
        padding-bottom: 3rem;
        max-width: 1500px;
    }

    /* -----------------------------------------------------
       HERO
    ----------------------------------------------------- */
    .hero {
        padding: 2.4rem 2.6rem;
        border-radius: 26px;
        background:
            linear-gradient(135deg, rgba(37,99,235,0.28), rgba(14,165,233,0.05) 60%);
        border: 1px solid rgba(148,163,184,0.16);
        box-shadow:
            0 25px 60px rgba(0,0,0,0.35),
            inset 0 1px 0 rgba(255,255,255,0.04);
        margin-bottom: 1.75rem;
        position: relative;
        overflow: hidden;
    }
    .hero::after {
        content: "";
        position: absolute;
        top: -50%;
        right: -10%;
        width: 400px;
        height: 400px;
        background: radial-gradient(circle, rgba(56,189,248,0.18), transparent 70%);
        pointer-events: none;
    }
    .hero-badge {
        display: inline-block;
        padding: 6px 14px;
        border-radius: 999px;
        font-size: 0.75rem;
        font-weight: 700;
        letter-spacing: 0.06em;
        color: #7dd3fc;
        background: rgba(14,165,233,0.14);
        border: 1px solid rgba(125,211,252,0.22);
        margin-bottom: 14px;
    }
    .hero-title {
        font-size: 2.75rem;
        line-height: 1.12;
        font-weight: 800;
        margin-bottom: 0.7rem;
        color: #f8fafc;
        letter-spacing: -0.02em;
    }
    .hero-subtitle {
        color: #9fb0c7;
        font-size: 1.02rem;
        max-width: 900px;
        line-height: 1.7;
    }

    /* -----------------------------------------------------
       SECTION LABELS
    ----------------------------------------------------- */
    .section-title {
        font-size: 1.2rem;
        font-weight: 750;
        color: #f8fafc;
        margin-top: 1.4rem;
        margin-bottom: 0.7rem;
        display: flex;
        align-items: center;
        gap: 8px;
    }
    .section-subtitle {
        color: #8b98ac;
        font-size: 0.9rem;
        margin-top: -0.4rem;
        margin-bottom: 1.1rem;
    }

    /* -----------------------------------------------------
       CARDS
    ----------------------------------------------------- */
    .glass-card {
        background: rgba(15, 23, 42, 0.75);
        border: 1px solid rgba(148,163,184,0.14);
        border-radius: 20px;
        padding: 1.3rem;
        box-shadow: 0 12px 38px rgba(0,0,0,0.24);
        backdrop-filter: blur(6px);
    }

    .metric-card {
        padding: 1.2rem 1.3rem;
        border-radius: 18px;
        background: linear-gradient(160deg, rgba(20,29,50,0.9), rgba(12,19,35,0.9));
        border: 1px solid rgba(148,163,184,0.14);
        min-height: 125px;
        transition: border-color 0.2s ease, transform 0.2s ease;
    }
    .metric-card:hover {
        border-color: rgba(96,165,250,0.35);
        transform: translateY(-2px);
    }
    .metric-label {
        color: #94a3b8;
        font-size: 0.76rem;
        text-transform: uppercase;
        letter-spacing: 0.07em;
        margin-bottom: 0.55rem;
        font-weight: 600;
    }
    .metric-value {
        font-size: 1.8rem;
        font-weight: 800;
        color: #f8fafc;
        letter-spacing: -0.01em;
    }
    .metric-note {
        margin-top: 0.3rem;
        font-size: 0.78rem;
        color: #64748b;
    }

    /* -----------------------------------------------------
       VERDICTS
    ----------------------------------------------------- */
    .verdict-danger, .verdict-safe {
        padding: 1.55rem 1.7rem;
        border-radius: 22px;
        box-shadow: 0 18px 45px rgba(0,0,0,0.22);
        position: relative;
    }
    .verdict-danger {
        background: linear-gradient(135deg, rgba(239,68,68,0.20), rgba(127,29,29,0.10));
        border: 1px solid rgba(248,113,113,0.4);
    }
    .verdict-safe {
        background: linear-gradient(135deg, rgba(34,197,94,0.18), rgba(20,83,45,0.08));
        border: 1px solid rgba(74,222,128,0.35);
    }
    .verdict-label {
        font-size: 0.76rem;
        text-transform: uppercase;
        letter-spacing: 0.09em;
        color: #94a3b8;
        margin-bottom: 0.45rem;
        font-weight: 700;
    }
    .verdict-title {
        font-size: 1.75rem;
        font-weight: 850;
        margin-bottom: 0.5rem;
        color: white;
    }
    .verdict-description {
        color: #cbd5e1;
        line-height: 1.65;
    }

    /* -----------------------------------------------------
       IMAGE LABELS
    ----------------------------------------------------- */
    .image-heading {
        font-size: 0.94rem;
        font-weight: 750;
        color: #e2e8f0;
        margin-bottom: 0.55rem;
    }

    /* -----------------------------------------------------
       STATUS DOTS
    ----------------------------------------------------- */
    .status-row {
        display: flex;
        align-items: center;
        gap: 9px;
        font-size: 0.86rem;
        color: #cbd5e1;
        margin-bottom: 0.55rem;
    }
    .dot-green {
        width: 9px;
        height: 9px;
        background: #22c55e;
        border-radius: 50%;
        box-shadow: 0 0 10px rgba(34,197,94,0.8);
    }
    .dot-blue {
        width: 9px;
        height: 9px;
        background: #38bdf8;
        border-radius: 50%;
        box-shadow: 0 0 10px rgba(56,189,248,0.8);
    }

    /* -----------------------------------------------------
       STREAMLIT BUTTON
    ----------------------------------------------------- */
    .stButton > button {
        width: 100%;
        border-radius: 14px;
        padding: 0.8rem 1rem;
        font-weight: 750;
        border: 1px solid rgba(96,165,250,0.35);
        background: linear-gradient(135deg, #2563eb, #0284c7);
        color: white;
        box-shadow: 0 12px 28px rgba(37,99,235,0.28);
        transition: 0.2s ease-in-out;
    }
    .stButton > button:hover {
        transform: translateY(-2px);
        border-color: #7dd3fc;
        box-shadow: 0 16px 34px rgba(37,99,235,0.36);
    }
    .stButton > button:active {
        transform: translateY(0);
    }

    /* -----------------------------------------------------
       INPUTS
    ----------------------------------------------------- */
    div[data-baseweb="input"] > div,
    div[data-baseweb="select"] > div {
        background: rgba(15,23,42,0.85) !important;
        border-color: rgba(148,163,184,0.2) !important;
        border-radius: 10px !important;
    }
    div[data-testid="stFileUploader"] {
        border-radius: 16px;
        background: rgba(15,23,42,0.5);
        border: 1px dashed rgba(148,163,184,0.25);
    }

    /* -----------------------------------------------------
       EXPANDER
    ----------------------------------------------------- */
    details {
        background: rgba(15,23,42,0.62);
        border: 1px solid rgba(148,163,184,0.14);
        border-radius: 16px;
        padding: 0.3rem 0.6rem;
    }
    summary {
        font-weight: 600;
    }

    /* -----------------------------------------------------
       FOOTER
    ----------------------------------------------------- */
    .footer {
        text-align: center;
        color: #5c6b81;
        font-size: 0.8rem;
        margin-top: 3rem;
        padding-top: 1.2rem;
        border-top: 1px solid rgba(148,163,184,0.10);
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ============================================================
# LOAD MODEL + CONFIG ONCE
# ============================================================
@st.cache_resource
def get_model():
    return load_model()


@st.cache_resource
def get_config():
    return load_config()


# ============================================================
# HELPERS
# ============================================================
def similarity_percent(score):
    """
    Convert cosine-like similarity to simple
    human-readable percentage representation.
    This is display-only, not model confidence.
    """
    return max(0.0, min(100.0, score * 100.0))


def get_margin_status(hybrid_score, threshold):
    margin = hybrid_score - threshold
    absolute_margin = abs(margin)
    if absolute_margin < 0.15:
        return ("Borderline", "Decision is close to the learned threshold.")
    elif absolute_margin < 0.50:
        return ("Moderate", "Model shows a moderate separation from the threshold.")
    else:
        return ("Strong", "Model score is clearly separated from the threshold.")


# ============================================================
# SIDEBAR
# ============================================================
with st.sidebar:
    st.markdown(
        """
        <h2 style="margin-bottom:4px;color:#f8fafc;">
            🛡️ DeliveryGuard
        </h2>
        <p style="color:#94a3b8;font-size:0.85rem;margin-bottom:1.5rem;">
            AI Complaint Verification Console
        </p>
        """,
        unsafe_allow_html=True,
    )

    st.markdown("### System Status")
    st.markdown(
        """
        <div class="status-row">
            <div class="dot-green"></div>
            Package verifier ready
        </div>
        <div class="status-row">
            <div class="dot-blue"></div>
            DINOv2 feature engine
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.divider()
    st.markdown("### Verification Pipeline")
    st.markdown(
        """
        **1.** Reference image
        **2.** Customer image
        **3.** Global feature comparison
        **4.** Local patch comparison
        **5.** Hybrid fraud decision
        """
    )

    st.divider()
    try:
        config = get_config()
        st.markdown("### Deployment Model")
        st.caption("DINOv2 ViT-S/14")
        st.metric("Global Weight", f"{config['alpha_global']:.0%}")
        st.metric("Local Weight", f"{config['alpha_patch']:.0%}")
        st.metric("Decision Threshold", f"{config['threshold']:.3f}")
    except Exception as error:
        st.error(f"Configuration error: {error}")

# ============================================================
# HERO
# ============================================================
st.markdown(
    """
    <div class="hero">
        <div class="hero-badge">
            AI-POWERED DELIVERY VERIFICATION
        </div>
        <div class="hero-title">
            Food Delivery Complaint Intelligence
        </div>
        <div class="hero-subtitle">
            Compare dispatch and complaint evidence to identify
            possible package-condition changes using global and
            local visual intelligence.
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# ============================================================
# CASE DETAILS
# ============================================================
st.markdown(
    '<div class="section-title">Case Information</div>',
    unsafe_allow_html=True,
)

case_col1, case_col2, case_col3 = st.columns([1.5, 1, 1])

with case_col1:
    order_id = st.text_input("Order ID", placeholder="e.g. O011")

with case_col2:
    complaint_type = st.selectbox(
        "Complaint Type",
        [
            "Package Tampering",
            "Package Damage",
            "Seal Broken",
            "Leakage",
            "Other",
        ],
    )

with case_col3:
    review_mode = st.selectbox(
        "Review Mode",
        ["AI Assisted", "Manual Review"],
    )

# ============================================================
# IMAGE UPLOAD
# ============================================================
st.markdown(
    """
    <div class="section-title">
        Visual Evidence
    </div>
    <div class="section-subtitle">
        Upload the reference package image and the customer
        complaint image for comparison.
    </div>
    """,
    unsafe_allow_html=True,
)

upload_col1, upload_col2 = st.columns(2)

with upload_col1:
    st.markdown(
        '<div class="image-heading">📦 Restaurant / Reference Image</div>',
        unsafe_allow_html=True,
    )
    reference_file = st.file_uploader(
        "Reference image",
        type=["jpg", "jpeg", "png", "webp"],
        key="reference",
        label_visibility="collapsed",
    )
    if reference_file is not None:
        reference_image = Image.open(reference_file).convert("RGB")
        st.image(reference_image, use_container_width=True)
    else:
        reference_image = None

with upload_col2:
    st.markdown(
        '<div class="image-heading">📸 Customer / Complaint Image</div>',
        unsafe_allow_html=True,
    )
    customer_file = st.file_uploader(
        "Customer image",
        type=["jpg", "jpeg", "png", "webp"],
        key="customer",
        label_visibility="collapsed",
    )
    if customer_file is not None:
        customer_image = Image.open(customer_file).convert("RGB")
        st.image(customer_image, use_container_width=True)
    else:
        customer_image = None

# ============================================================
# ANALYZE BUTTON
# ============================================================
st.markdown("<br>", unsafe_allow_html=True)
analyze_clicked = st.button("🔍 Analyze Package Integrity", type="primary")

# ============================================================
# ANALYSIS
# ============================================================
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

    # --------------------------------------------------------
    # LOAD MODEL + RUN VERIFICATION
    # --------------------------------------------------------
    try:
        with st.status(
            "Running AI package verification...", expanded=True
        ) as status:
            st.write("Loading DINOv2 visual intelligence...")
            model = get_model()
            config = get_config()
            time.sleep(0.2)

            st.write("Extracting global package representation...")
            time.sleep(0.2)

            st.write("Comparing local package regions...")
            result = verify_package(
                model=model,
                reference_image=reference_image,
                customer_image=customer_image,
                config=config,
            )

            st.write("Applying hybrid cost-sensitive decision rule...")
            time.sleep(0.2)

            status.update(
                label="Verification complete",
                state="complete",
                expanded=False,
            )
    except Exception as error:
        st.error(f"Verification failed: {error}")
        st.stop()

    # ========================================================
    # RESULTS HEADER
    # ========================================================
    st.markdown(
        '<div class="section-title">Verification Result</div>',
        unsafe_allow_html=True,
    )

    # ========================================================
    # VERDICT
    # ========================================================
    if result["tampering_detected"]:
        st.markdown(
            f"""
            <div class="verdict-danger">
                <div class="verdict-label">
                    ORDER {order_id.upper()} • AI VERDICT
                </div>
                <div class="verdict-title">
                    ⚠ Package Condition Changed
                </div>
                <div class="verdict-description">
                    The customer image shows sufficient visual
                    difference from the reference package to be
                    flagged for possible tampering, damage, or
                    package-condition change.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f"""
            <div class="verdict-safe">
                <div class="verdict-label">
                    ORDER {order_id.upper()} • AI VERDICT
                </div>
                <div class="verdict-title">
                    ✓ Package Condition Appears Consistent
                </div>
                <div class="verdict-description">
                    The visual evidence is consistent with the
                    package being in a similar condition across
                    the reference and customer images.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # ========================================================
    # METRICS
    # ========================================================
    st.markdown(
        '<div class="section-title">Visual Similarity Analysis</div>',
        unsafe_allow_html=True,
    )

    metric_col1, metric_col2, metric_col3, metric_col4 = st.columns(4)

    global_percentage = similarity_percent(result["global_similarity"])
    patch_percentage = similarity_percent(result["patch_similarity"])

    with metric_col1:
        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-label">Global Similarity</div>
                <div class="metric-value">{global_percentage:.1f}%</div>
                <div class="metric-note">Overall package appearance</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with metric_col2:
        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-label">Local Similarity</div>
                <div class="metric-value">{patch_percentage:.1f}%</div>
                <div class="metric-note">Patch-level correspondence</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with metric_col3:
        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-label">Hybrid Score</div>
                <div class="metric-value">{result['hybrid_score']:.3f}</div>
                <div class="metric-note">Fused AI decision score</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with metric_col4:
        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-label">Decision Threshold</div>
                <div class="metric-value">{result['threshold']:.3f}</div>
                <div class="metric-note">Cost-sensitive boundary</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # ========================================================
    # SCORE VISUALIZATION
    # ========================================================
    st.markdown(
        '<div class="section-title">Decision Boundary</div>',
        unsafe_allow_html=True,
    )

    margin_status, margin_description = get_margin_status(
        result["hybrid_score"], result["threshold"]
    )

    gauge_col1, gauge_col2 = st.columns([2, 1])

    with gauge_col1:
        difference = result["hybrid_score"] - result["threshold"]
        if difference >= 0:
            st.success(
                f"Hybrid score is {difference:.3f} above "
                f"the threshold → Same Condition"
            )
        else:
            st.error(
                f"Hybrid score is {abs(difference):.3f} below "
                f"the threshold → Condition Changed"
            )

    with gauge_col2:
        st.metric(
            "Boundary Separation",
            margin_status,
            f"{abs(result['decision_margin']):.3f}",
        )

    st.caption(margin_description)

    # ========================================================
    # REVIEW RECOMMENDATION
    # ========================================================
    st.markdown(
        '<div class="section-title">AI Review Recommendation</div>',
        unsafe_allow_html=True,
    )

    if result["tampering_detected"]:
        st.warning(
            """
            **Escalate for complaint review.**
            Visual evidence indicates a package-condition
            change. This should be combined with order details,
            complaint text, food verification, and customer
            history before issuing the final fraud decision.
            """
        )
    else:
        st.info(
            """
            **No strong package-condition change detected.**
            Package integrity alone does not strongly support
            the complaint. Continue evaluating the remaining
            complaint evidence before making the final decision.
            """
        )

    # ========================================================
    # TECHNICAL DIAGNOSTICS
    # ========================================================
    with st.expander("🧠 Technical Model Diagnostics"):
        diagnostic_col1, diagnostic_col2 = st.columns(2)

        with diagnostic_col1:
            st.markdown("#### Raw Scores")
            st.write(
                {
                    "Global cosine similarity": round(
                        result["global_similarity"], 6
                    ),
                    "Patch similarity": round(result["patch_similarity"], 6),
                    "Hybrid score": round(result["hybrid_score"], 6),
                    "Threshold": round(result["threshold"], 6),
                }
            )

        with diagnostic_col2:
            st.markdown("#### Deployment Configuration")
            st.write(
                {
                    "Model": "DINOv2 ViT-S/14",
                    "Global weight": result["global_weight"],
                    "Patch weight": result["patch_weight"],
                    "Decision rule": "Hybrid ≥ threshold → Same",
                    "Tampering-sensitive training": "80% minimum changed recall",
                }
            )

        st.markdown("#### Standardized Features")
        st.code(
            f"""
Global Z-score : {result['global_z']:.6f}
Patch Z-score  : {result['patch_z']:.6f}
Hybrid =
({result['global_weight']:.2f} × Global Z)
+
({result['patch_weight']:.2f} × Patch Z)
Hybrid score   = {result['hybrid_score']:.6f}
Threshold      = {result['threshold']:.6f}
Margin         = {result['decision_margin']:.6f}
            """.strip()
        )

    # ========================================================
    # CASE SUMMARY
    # ========================================================
    with st.expander("📋 Case Summary"):
        summary_data = {
            "Order ID": order_id.upper(),
            "Complaint Type": complaint_type,
            "Review Mode": review_mode,
            "Package Decision": result["decision"],
            "Possible Tampering": "Yes" if result["tampering_detected"] else "No",
        }
        st.json(summary_data)

# ============================================================
# EMPTY STATE
# ============================================================
else:
    st.markdown(
        """
        <div style="text-align:center;padding:2rem 1rem;color:#64748b;">
            Upload both package images and select
            <strong style="color:#94a3b8;">
                Analyze Package Integrity
            </strong>
            to begin verification.
        </div>
        """,
        unsafe_allow_html=True,
    )

# ============================================================
# FOOTER
# ============================================================
st.markdown(
    """
    <div class="footer">
        DeliveryGuard AI • Food Delivery Complaint Verification
        & Fraud Detection System
    </div>
    """,
    unsafe_allow_html=True,
)