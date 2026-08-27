"""Simple optical mark recognition (OMR) scanner.

Usage:
    python main.py
    python main.py images/image.jpg.jpeg --key B,C,A,D,B --show

The input should contain one horizontal row of equally sized answer bubbles per
question.  A QR code can identify the candidate or exam paper.  The program
detects the bubbles, reads the darkest selection in each row, prints the result,
and writes an annotated image to ``results/``.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

import cv2
import mysql.connector
import numpy as np


CHOICES = "ABCD"


def get_qr_ids(qr_values: Sequence[str]) -> tuple[int, int]:
    """Read numeric candidate and exam IDs from a JSON QR payload."""
    if not qr_values:
        raise RuntimeError("A QR code is required and must contain candidate_id and exam_id.")
    try:
        payload = json.loads(qr_values[0])
        candidate_id = int(payload["candidate_id"])
        exam_id = int(payload["exam_id"])
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise RuntimeError(
            'QR data must be JSON such as {"candidate_id": 123, "exam_id": 456}.'
        ) from error
    return candidate_id, exam_id


def save_scan(
    qr_values: Sequence[str],
    answers: Sequence[str],
    score: int,
    host: str,
    port: int,
    user: str,
    database: str,
    table: str,
) -> None:
    """Save one scan using the fixed omr table schema."""
    password = os.environ.get("MYSQL_PASSWORD")
    if password is None:
        raise RuntimeError("Set MYSQL_PASSWORD before using --save-db.")
    candidate_id, exam_id = get_qr_ids(qr_values)
    connection = mysql.connector.connect(
        host=host, port=port, user=user, password=password, database=database
    )
    try:
        cursor = connection.cursor()
        cursor.execute(
            f"INSERT INTO `{table}` "
            "(candidate_id, exam_id, answers, score, scan_time) "
            "VALUES (%s, %s, %s, %s, %s)",
            (
                candidate_id,
                exam_id,
                ",".join(answers),
                score,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        connection.commit()
        cursor.close()
    finally:
        connection.close()
    print(f"Saved candidate {candidate_id}, exam {exam_id} to `{table}`.")


def show_database_rows(
    host: str,
    port: int,
    user: str,
    database: str,
    table: str,
) -> None:
    """Print existing rows from a MySQL table."""
    password = os.environ.get("MYSQL_PASSWORD")
    if password is None:
        raise RuntimeError("Set MYSQL_PASSWORD before using --show-db.")
    connection = mysql.connector.connect(
        host=host, port=port, user=user, password=password, database=database
    )
    try:
        cursor = connection.cursor()
        cursor.execute(f"SELECT * FROM `{table}`")
        for row in cursor.fetchall():
            print(row)
        cursor.close()
    finally:
        connection.close()


def find_bubbles(gray: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Return bounding boxes for round answer bubbles, top-to-bottom."""
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    binary = cv2.adaptiveThreshold(
        blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV, 31, 8,
    )
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    boxes: list[tuple[int, int, int, int]] = []
    image_area = gray.shape[0] * gray.shape[1]
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        area = cv2.contourArea(contour)
        ratio = w / h if h else 0
        # Relative limits work for both photographed paper and screenshots.
        if image_area * 0.00003 < area < image_area * 0.02 and 0.70 < ratio < 1.35:
            boxes.append((x, y, w, h))

    # Remove overlapping duplicates, keeping the larger contour.
    boxes.sort(key=lambda box: box[2] * box[3], reverse=True)
    unique: list[tuple[int, int, int, int]] = []
    for box in boxes:
        x, y, w, h = box
        cx, cy = x + w / 2, y + h / 2
        if not any(abs(cx - (ux + uw / 2)) < min(w, uw) * .55 and
                   abs(cy - (uy + uh / 2)) < min(h, uh) * .55
                   for ux, uy, uw, uh in unique):
            unique.append(box)
    return sorted(unique, key=lambda box: (box[1], box[0]))


def group_rows(boxes: Sequence[tuple[int, int, int, int]]) -> list[list[tuple[int, int, int, int]]]:
    """Group bubble boxes by their vertical centre and sort each row left-to-right."""
    if not boxes:
        return []
    typical_height = float(np.median([box[3] for box in boxes]))
    tolerance = max(12, typical_height * 0.8)
    rows: list[list[tuple[int, int, int, int]]] = []
    for box in boxes:
        center_y = box[1] + box[3] / 2
        for row in rows:
            row_center = np.mean([item[1] + item[3] / 2 for item in row])
            if abs(center_y - row_center) <= tolerance:
                row.append(box)
                break
        else:
            rows.append([box])
    return [sorted(row, key=lambda box: box[0]) for row in rows]


def fill_ratio(binary: np.ndarray, box: tuple[int, int, int, int]) -> float:
    """Measure ink in the central 55% of a bubble, avoiding its outline."""
    x, y, w, h = box
    pad_x, pad_y = int(w * .23), int(h * .23)
    inner = binary[y + pad_y:y + h - pad_y, x + pad_x:x + w - pad_x]
    return cv2.countNonZero(inner) / inner.size if inner.size else 0.0


def read_qr_codes(image: np.ndarray) -> tuple[list[str], list[np.ndarray]]:
    """Decode all QR codes and return their text plus corner points."""
    detector = cv2.QRCodeDetector()
    try:
        found, decoded, points, _ = detector.detectAndDecodeMulti(image)
    except (AttributeError, cv2.error):
        found, decoded, points = False, [], None
    if found and points is not None:
        return [value for value in decoded if value], list(points)

    value, single_points, _ = detector.detectAndDecode(image)
    return ([value] if value else []), ([single_points] if value and single_points is not None else [])


def scan(
    image_path: Path,
    answer_key: list[str],
    output_path: Path,
    show: bool = False,
    require_qr: bool = False,
    save_db: bool = False,
    db_host: str = "127.0.0.1",
    db_port: int = 3306,
    db_user: str = "root",
    db_name: str = "nesa_db",
    db_table: str = "omr",
) -> int:
    image = cv2.imread(str(image_path))
    if image is None:
        raise FileNotFoundError(f"Cannot read image: {image_path}")

    qr_values, qr_points = read_qr_codes(image)
    if qr_values:
        print("QR code(s):")
        for value in qr_values:
            print(f"  {value}")
    elif require_qr:
        raise RuntimeError("No QR code found. Exam mode requires a readable QR code.")

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    # QR finder patterns are square contours, so exclude decoded QR areas from OMR detection.
    bubble_gray = gray.copy()
    for points in qr_points:
        corners = np.int32(points).reshape((-1, 2))
        x, y, width, height = cv2.boundingRect(corners)
        padding = 20
        cv2.rectangle(
            bubble_gray,
            (max(0, x - padding), max(0, y - padding)),
            (min(bubble_gray.shape[1], x + width + padding), min(bubble_gray.shape[0], y + height + padding)),
            255,
            -1,
        )

    # Ink becomes white. Otsu adapts to different lighting conditions.
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    rows = group_rows(find_bubbles(bubble_gray))
    # Answer rows contain four bubbles plus a possible question-number contour.
    rows = [
        row for row in rows
        if len(CHOICES) <= len(row) <= len(CHOICES) + 2
    ]
    rows = [row[-len(CHOICES):] for row in rows]

    if not rows:
        raise RuntimeError("No answer rows found. Use a clearer image with visible round bubbles.")

    annotated = image.copy()
    for points in qr_points:
        corners = np.int32(points).reshape((-1, 1, 2))
        cv2.polylines(annotated, [corners], True, (0, 220, 0), 2)
    score = 0
    answers: list[str] = []
    print(f"Found {len(rows)} question row(s).\n")
    for number, row in enumerate(rows, start=1):
        ratios = [fill_ratio(ink, box) for box in row]
        selected_index = int(np.argmax(ratios))
        selected = CHOICES[selected_index]
        ordered = sorted(ratios, reverse=True)
        # A mark must have meaningful central ink and be distinct from its runner-up.
        marked = ratios[selected_index] >= 0.18 and (len(ordered) == 1 or ordered[0] > ordered[1] * 1.25)
        answer = selected if marked else "BLANK/AMBIGUOUS"
        answers.append(answer)
        correct = number <= len(answer_key) and answer == answer_key[number - 1]
        score += correct

        color = (0, 180, 0) if correct else (0, 0, 255)
        for index, box in enumerate(row):
            x, y, w, h = box
            cv2.rectangle(annotated, (x, y), (x + w, y + h), color if index == selected_index and marked else (255, 170, 0), 2)
        x, y, _, _ = row[0]
        label = f"Q{number}: {answer}" + ("  OK" if correct else (f"  key: {answer_key[number - 1]}" if number <= len(answer_key) else ""))
        cv2.putText(annotated, label, (max(5, x - 145), max(20, y - 8)), cv2.FONT_HERSHEY_SIMPLEX, .48, color, 2)
        print(f"Q{number}: {answer}" + (f"  (correct: {answer_key[number - 1]})" if number <= len(answer_key) else ""))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(output_path), annotated)
    if show:
        cv2.imshow("Original OMR image", image)
        cv2.imshow("OMR result", annotated)
        print("Press any key in an image window to close it.")
        cv2.waitKey(0)
        cv2.destroyAllWindows()
    if answer_key:
        print(f"\nScore: {score}/{min(len(rows), len(answer_key))}")
    if save_db:
        save_scan(qr_values, answers, score, db_host, db_port, db_user, db_name, db_table)
    print(f"Annotated image: {output_path}")
    return score


def parse_key(value: str) -> list[str]:
    key = [answer.strip().upper() for answer in value.split(",") if answer.strip()]
    invalid = set(key) - set(CHOICES)
    if invalid:
        raise argparse.ArgumentTypeError("Answer key must use only A, B, C, and D.")
    return key


def main() -> None:
    parser = argparse.ArgumentParser(description="Read and score a four-choice OMR sheet.")
    parser.add_argument(
        "image", nargs="?", type=Path, default=Path("images/image.jpg.jpeg"),
        help="Path to the completed OMR image (default: images/image.jpg.jpeg)",
    )
    parser.add_argument("--key", type=parse_key, default=[], help="Comma-separated answers, e.g. B,C,A,D")
    parser.add_argument("--output", type=Path, default=Path("results/omr_result.jpg"), help="Annotated result image")
    parser.add_argument("--show", action="store_true", help="Display the original and annotated images")
    parser.add_argument("--require-qr", action="store_true", help="Reject images without a readable QR code")
    parser.add_argument("--save-db", action="store_true", help="Save the scan to MySQL")
    parser.add_argument("--db-host", default="127.0.0.1")
    parser.add_argument("--db-port", type=int, default=3306)
    parser.add_argument("--db-user", default="root")
    parser.add_argument("--db-name", default="nesa_db")
    parser.add_argument("--db-table", default="omr")
    parser.add_argument("--show-db", action="store_true", help="Print rows from the database")
    parser.add_argument("--read-table", default="qmr", help="Table to read with --show-db (default: qmr)")
    args = parser.parse_args()
    if args.show_db:
        show_database_rows(args.db_host, args.db_port, args.db_user, args.db_name, args.read_table)
    else:
        scan(
        args.image, args.key, args.output, args.show, args.require_qr, args.save_db,
        args.db_host, args.db_port, args.db_user, args.db_name, args.db_table,
        )


if __name__ == "__main__":
    main()
