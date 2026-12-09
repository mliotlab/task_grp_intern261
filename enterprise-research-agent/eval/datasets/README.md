
# Evaluation datasets

## Questions

- **Dataset v0** (`v0/questions.jsonl`): 15 câu hỏi baseline. Dataset v0 được đóng băng; không chỉnh sửa các câu hỏi đã có.
- **Dataset v1** (`v1/questions.jsonl`): 30 câu hỏi, gồm 15 câu đầu được giữ nguyên từ v0 và 15 câu mới (`q16–q30`).
- 11 câu sử dụng nhiều tài liệu: `q10`, `q11`, `q13`, `q14`, `q24`, `q25`, `q26`, `q27`, `q28`, `q29`, `q30`.

Một phiên bản dataset được đóng băng khi báo cáo đánh giá tương ứng đã được công bố.

## Corpus

Corpus v1 sử dụng 27 PDF:
- 10 tài liệu kế thừa từ Corpus v0.
- 17 tài liệu bổ sung cho các câu `q16–q30`.

Giữ nguyên tên file chính xác như cột `Filename`. Không đổi tên tùy ý vì các trường `source_documents` trong JSONL tham chiếu trực tiếp tới những tên này.

### Corpus v0

| Filename | NIST source | License / rights |
|---|---|---|
| `NIST-SP-800-122.pdf` | [SP 800-122](https://csrc.nist.gov/pubs/sp/800/122/final) | Public domain (U.S.)* |
| `NIST-SP-800-190.pdf` | [SP 800-190](https://csrc.nist.gov/pubs/sp/800/190/final) | Public domain (U.S.)* |
| `NIST-SP-800-204.pdf` | [SP 800-204](https://csrc.nist.gov/pubs/sp/800/204/final) | Public domain (U.S.)* |
| `NIST-SP-800-204A.pdf` | [SP 800-204A](https://csrc.nist.gov/pubs/sp/800/204/a/final) | Public domain (U.S.)* |
| `NIST-SP-800-207.pdf` | [SP 800-207](https://csrc.nist.gov/pubs/sp/800/207/final) | Public domain (U.S.)* |
| `NIST-SP-800-207A.pdf` | [SP 800-207A](https://csrc.nist.gov/pubs/sp/800/207/a/final) | Public domain (U.S.)* |
| `NIST-SP-800-218.pdf` | [SP 800-218](https://csrc.nist.gov/pubs/sp/800/218/final) | Public domain (U.S.)* |
| `NIST-SP-800-218A.pdf` | [SP 800-218A](https://csrc.nist.gov/pubs/sp/800/218/a/final) | Public domain (U.S.)* |
| `NIST-SP-800-30r1.pdf` | [SP 800-30 Rev. 1](https://csrc.nist.gov/pubs/sp/800/30/r1/final) | Public domain (U.S.)* |
| `NIST-SP-800-61r3.pdf` | [SP 800-61 Rev. 3](https://csrc.nist.gov/pubs/sp/800/61/r3/final) | Public domain (U.S.)* |

### Corpus v1 – 17 tài liệu bổ sung

| Filename | NIST source | License / rights |
|---|---|---|
| `NIST-SP-800-37r2.pdf` | [SP 800-37 Rev. 2](https://csrc.nist.gov/pubs/sp/800/37/r2/final) | Public domain (U.S.)* |
| `NIST-SP-800-161r1-upd1.pdf` | [SP 800-161 Rev. 1, Update 1](https://csrc.nist.gov/pubs/sp/800/161/r1/upd1/final) | Public domain (U.S.)* |
| `NIST-SP-800-162-upd2.pdf` | [SP 800-162, Update 2](https://csrc.nist.gov/pubs/sp/800/162/upd2/final) | Public domain (U.S.)* |
| `NIST-SP-800-137.pdf` | [SP 800-137](https://csrc.nist.gov/pubs/sp/800/137/final) | Public domain (U.S.)* |
| `NIST-SP-800-92.pdf` | [SP 800-92](https://csrc.nist.gov/pubs/sp/800/92/final) | Public domain (U.S.)* |
| `NIST-SP-800-94.pdf` | [SP 800-94](https://csrc.nist.gov/pubs/sp/800/94/final) | Public domain (U.S.)* |
| `NIST-SP-800-150.pdf` | [SP 800-150](https://csrc.nist.gov/pubs/sp/800/150/final) | Public domain (U.S.)* |
| `NIST-SP-800-82r3.pdf` | [SP 800-82 Rev. 3](https://csrc.nist.gov/pubs/sp/800/82/r3/final) | Public domain (U.S.)* |
| `NIST-SP-800-39.pdf` | [SP 800-39](https://csrc.nist.gov/pubs/sp/800/39/final) | Public domain (U.S.)* |
| `NIST-SP-800-86.pdf` | [SP 800-86](https://csrc.nist.gov/pubs/sp/800/86/final) | Public domain (U.S.)* |
| `NIST-SP-800-204B.pdf` | [SP 800-204B](https://csrc.nist.gov/pubs/sp/800/204/b/final) | Public domain (U.S.)* |
| `NIST-SP-800-204D.pdf` | [SP 800-204D](https://csrc.nist.gov/pubs/sp/800/204/d/final) | Public domain (U.S.)* |
| `NIST-SP-800-53r5-upd1.pdf` | [SP 800-53 Rev. 5](https://csrc.nist.gov/pubs/sp/800/53/r5/upd1/final) | Public domain (U.S.)* |
| `NIST-SP-800-53B-upd1.pdf` | [SP 800-53B](https://csrc.nist.gov/pubs/sp/800/53/b/upd1/final) | Public domain (U.S.)* |
| `NIST-SP-800-144.pdf` | [SP 800-144](https://csrc.nist.gov/pubs/sp/800/144/final) | Public domain (U.S.)* |
| `NIST-SP-800-210.pdf` | [SP 800-210](https://csrc.nist.gov/pubs/sp/800/210/final) | Public domain (U.S.)* |
| `NIST-SP-800-34r1-upd1.pdf` | [SP 800-34 Rev. 1, Update 1](https://csrc.nist.gov/pubs/sp/800/34/r1/upd1/final) | Public domain (U.S.)* |

### License and attribution

\* **Public domain (U.S.):** NIST publications are generally public domain in the United States as works of the U.S. Government. Appropriate source attribution is requested.

This status does not automatically apply to third-party material included in a publication. Any content separately marked as copyrighted must be treated according to its own rights notice and excluded from redistribution unless permission is available.

Recommended attribution:

> Reprinted courtesy of the National Institute of Standards and Technology, U.S. Department of Commerce. Not copyrightable in the United States.

Sources:
- [NIST Copyrights and Disclaimers](https://www.nist.gov/copyrights-disclaimers)
- [NIST Research Library – publication reuse](https://www.nist.gov/nist-research-library/library-faqs)

### Download and setup

1. Open the corresponding official NIST source link above.
2. Download the publication PDF from the NIST publication page.
3. Preserve the exact filename listed in the tables above. If the downloaded filename differs, rename it to match the dataset's `source_documents`.
4. Place the 10 Corpus v0 PDFs in `eval/datasets/v0/corpus/`.
5. Place all 27 PDFs in `eval/datasets/v1/corpus/`.

The corpus directories are local evaluation data and are not committed to Git.

[Team Drive – Corpus](https://drive.google.com/drive/folders/1W-kBFmMSytkPP-dhzDCH3N6dfCZoLVKP)

Corpus v1, consisting of 27 PDF files, is available in the `Corpus v1` folder in the [Team Drive – Corpus](https://drive.google.com/drive/folders/1W-kBFmMSytkPP-dhzDCH3N6dfCZoLVKP). All team members should use this shared corpus when running evaluations on Dataset v1.

**Approval status:** Corpus v1 was approved by the mentor on December 5, 2026.
