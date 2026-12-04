# Food Vision AI — Ingredient Detection

YOLOv11 food detection model (`best.pt`) and its inference logic (`yolo_core.py`).
The UI lives in the web app at `/demo`, on the "Ingredients" tab.
Training data: `data/ingredients_detect/`.

## Setup

1. Place your trained model file `best.pt` in this folder
2. From the project root, use the root virtual environment:
```bash
   source venv/bin/activate
```
3. Install dependencies (from the project root):
```bash
   pip install -r requirements.txt
```

## Run

```bash
cd frontend && npm run dev
```

Opens at `http://localhost:3000/demo`

## Features

- Drag-and-drop image upload
- Real-time YOLO inference with adjustable confidence/IoU thresholds
- Annotated image output
- Detection chips with counts
- Distribution chart (Plotly)
- Detailed detection table with confidence bars
- Download annotated image and CSV results
