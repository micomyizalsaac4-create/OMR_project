"""Generate synthetic OMR sheets for local end-to-end testing."""

from pathlib import Path

import cv2
import numpy as np
import qrcode


OUTPUT = Path("images/test_students")
STUDENTS = [
    (1001, "ABCDA"),
    (1002, "BCDAB"),
    (1003, "CDABC"),
    (1004, "DABCD"),
    (1005, "ACBDA"),
    (1006, "BDACB"),
    (1007, "CADBD"),
    (1008, "DBACA"),
    (1009, "AACDD"),
    (1010, "DDCBA"),
]


def make_qr(text: str) -> np.ndarray:
    qr = qrcode.QRCode(version=3, box_size=8, border=4)
    qr.add_data(text)
    qr.make(fit=True)
    pil_image = qr.make_image(fill_color="black", back_color="white").convert("L")
    return np.array(pil_image)


def make_sheet(candidate_id: int, answers: str) -> np.ndarray:
    sheet = np.full((1000, 760, 3), 255, dtype=np.uint8)
    cv2.putText(sheet, "NESA NATIONAL EXAMINATION", (45, 55), cv2.FONT_HERSHEY_SIMPLEX, 1, (25, 25, 25), 2)
    cv2.putText(sheet, f"Candidate {candidate_id}", (45, 92), cv2.FONT_HERSHEY_SIMPLEX, .7, (25, 25, 25), 2)

    qr = make_qr(f'{{"candidate_id": {candidate_id}, "exam_id": 2026}}')
    qr = cv2.resize(qr, (180, 180), interpolation=cv2.INTER_NEAREST)
    sheet[25:205, 550:730] = cv2.cvtColor(qr, cv2.COLOR_GRAY2BGR)

    choices = "ABCD"
    for question, answer in enumerate(answers):
        y = 260 + question * 125
        cv2.putText(sheet, f"{question + 1}.", (55, y + 10), cv2.FONT_HERSHEY_SIMPLEX, .8, (25, 25, 25), 2)
        for index, choice in enumerate(choices):
            x = 230 + index * 105
            cv2.circle(sheet, (x, y), 27, (30, 30, 30), 3)
            cv2.putText(sheet, choice, (x - 12, y + 10), cv2.FONT_HERSHEY_SIMPLEX, .7, (30, 30, 30), 2)
            if choice == answer:
                cv2.circle(sheet, (x, y), 17, (30, 30, 30), -1)
    return sheet


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for candidate_id, answers in STUDENTS:
        image = make_sheet(candidate_id, answers)
        cv2.imwrite(str(OUTPUT / f"student_{candidate_id}.png"), image)
    print(f"Generated {len(STUDENTS)} test images in {OUTPUT}")


if __name__ == "__main__":
    main()