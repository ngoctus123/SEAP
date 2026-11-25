"""Idempotent seed for the SEAP Vietnamese IT presentation rubric v1.0.

Usage:
    python tools/seed_rubric_v1.py --tenant-id <UUID> --database-url <URL>
    DATABASE_URL=... python tools/seed_rubric_v1.py --tenant-id <UUID>
"""

import argparse
import hashlib
import json
import os
import sys
import uuid
from decimal import Decimal

import psycopg2
from psycopg2.extras import Json


RUBRIC_KEY = 'seap_vi_it_presentation_exp_v1'
RUBRIC_TITLE = 'Rubric Thử nghiệm Đánh giá Kỹ năng Thuyết trình Tiếng Việt Chuyên ngành CNTT (v1.0)'

CRITERIA = (
    {
        'criterion_key': 'fluency_delivery',
        'title': 'Độ trôi chảy & Phong thái Trình bày',
        'description': 'Đánh giá tốc độ nói, độ ổn định nhịp độ, ngắt nghỉ và việc sử dụng từ đệm trong bài thuyết trình.',
        'min_value': Decimal('0.00'),
        'max_value': Decimal('10.00'),
        'weight': Decimal('0.50'),
        'ordinal_position': 1,
    },
    {
        'criterion_key': 'structure_terminology',
        'title': 'Cấu trúc Bài thuyết trình & Thuật ngữ Chuyên ngành CNTT',
        'description': 'Đánh giá bố cục mở đầu, triển khai, kết luận, chuyển đoạn và mức độ sử dụng thuật ngữ CNTT.',
        'min_value': Decimal('0.00'),
        'max_value': Decimal('10.00'),
        'weight': Decimal('0.50'),
        'ordinal_position': 2,
    },
)

LEVELS = (
    ('fluency_delivery', 'EXCELLENT', '8.50', '10.00', '9.25',
     'Tốc độ nói tự nhiên, ổn định và dễ theo dõi xuyên suốt bài trình bày; ngắt nghỉ đúng nhịp cú pháp, hầu như không có khoảng lặng ngập ngừng kéo dài hay từ đệm thừa gây nhiễu.'),
    ('fluency_delivery', 'GOOD', '7.00', '8.40', '7.75',
     'Nhịp độ trình bày rõ ràng, có vài đoạn nhanh hoặc chậm nhẹ cục bộ nhưng không làm gián đoạn mạch hiểu; ít ngập ngừng kéo dài và số lượng từ đệm ở mức chấp nhận được.'),
    ('fluency_delivery', 'SATISFACTORY', '5.00', '6.90', '6.00',
     'Truyền đạt được nội dung chính nhưng nhịp nói thiếu ổn định (có đoạn vội hoặc rời rạc); xuất hiện nhiều lần ngập ngừng dài hoặc lặp từ đệm làm giảm sự trôi chảy.'),
    ('fluency_delivery', 'NEEDS_IMPROVEMENT', '0.00', '4.90', '3.50',
     'Trình bày đứt quãng nghiêm trọng, tốc độ quá chậm hoặc quá nhanh khiến người nghe khó tiếp nhận; liên tục ngưng trệ kéo dài hoặc lạm dụng dày đặc từ đệm.'),
    ('structure_terminology', 'EXCELLENT', '8.50', '10.00', '9.25',
     'Bố cục 3 phần (Mở đầu – Triển khai – Kết luận) mạch lạc, cân đối thời lượng; chuyển đoạn tự nhiên bằng các dấu hiệu diễn ngôn rõ ràng; sử dụng phong phú và chính xác thuật ngữ chuyên ngành CNTT.'),
    ('structure_terminology', 'GOOD', '7.00', '8.40', '7.75',
     'Có đầy đủ Mở đầu, Thân bài và Kết luận nhưng phần chuyển tiếp giữa các ý đôi chỗ còn đơn giản; sử dụng được phần lớn thuật ngữ CNTT cốt lõi của chủ đề.'),
    ('structure_terminology', 'SATISFACTORY', '5.00', '6.90', '6.00',
     'Cấu trúc còn sơ sài (thiếu lời mở đầu giới thiệu chủ đề hoặc kết thúc đột ngột không tóm tắt); sử dụng thuật ngữ chuyên ngành còn hạn chế hoặc thiên về ngôn ngữ đời thường.'),
    ('structure_terminology', 'NEEDS_IMPROVEMENT', '0.00', '4.90', '3.50',
     'Bài nói rời rạc, không nhận diện được cấu trúc Mở–Thân–Kết rõ ràng; hầu như không sử dụng thuật ngữ chuyên ngành CNTT cần thiết của chủ đề.'),
)

RULES = (
    ('OBS-RULE-01', 'fluency_delivery', 'speech_rate_global',
     'Tốc độ toàn bài ở vùng tối ưu 130–175 syllables/min; không quy thành điểm riêng nếu thiếu rules 02–04.',
     {'optimal_min': 130, 'optimal_max': 175, 'unit': 'syllables_per_min'}),
    ('OBS-RULE-02', 'fluency_delivery', 'speech_rate_window_30s',
     'Cửa sổ 30s, step 15s; tính CV; tạo span nếu tốc độ <100 hoặc >210 syllables/min.',
     {'window_sec': 30, 'step_sec': 15, 'cv_good_max': 0.20, 'cv_ok_max': 0.30}),
    ('OBS-RULE-03', 'fluency_delivery', 'waveform_pause',
     'Pause từ 2,500 ms; severe pause từ 4,000 ms theo energy threshold.',
     {'min_pause_ms': 2500, 'severe_pause_ms': 4000, 'energy_db_threshold': -40.0}),
    ('OBS-RULE-04', 'fluency_delivery', 'contextual_filler',
     'Phát hiện filler theo ngữ cảnh; không đếm overlap; giữ nguyên reduplication.',
     {'fillers': ['ừm', 'à', 'ờ', 'kiểu như', 'thì là', 'nói chung là'],
      'non_overlap': True, 'preserve_reduplication': True}),
    ('OBS-RULE-05', 'structure_terminology', 'structure_opening',
     'Tìm opening markers ở 25% đầu; nếu thiếu tạo ABSENCE_OBSERVED.',
     {'markers': ['xin chào', 'hôm nay', 'nhóm em', 'em xin trình bày', 'chủ đề'],
      'max_position_ratio': 0.25}),
    ('OBS-RULE-06', 'structure_terminology', 'structure_transition',
     'Tìm tối thiểu hai cụm chuyển đoạn.',
     {'markers': ['thứ nhất', 'thứ hai', 'tiếp theo', 'ngoài ra', 'tuy nhiên', 'chuyển sang', 'phần tiếp theo'],
      'min_count': 2}),
    ('OBS-RULE-07', 'structure_terminology', 'structure_conclusion',
     'Tìm conclusion marker từ 70% trở đi; nếu thiếu tạo ABSENCE_OBSERVED.',
     {'markers': ['tóm lại', 'kết luận', 'để kết thúc', 'qua phần trình bày', 'cảm ơn thầy cô', 'cảm ơn các bạn'],
      'min_position_ratio': 0.70}),
    ('OBS-RULE-08', 'structure_terminology', 'it_keyword_coverage',
     'Coverage từ khóa không phân biệt hoa thường, hỗ trợ code-switching Việt–Anh.',
     {'case_insensitive': True, 'code_switching_vi_en': True,
      'excellent_min_ratio': 0.75, 'good_min_ratio': 0.50}),
)


def _one(cur, query, params):
    cur.execute(query, params)
    row = cur.fetchone()
    if row is None:
        raise RuntimeError('Không thể resolve bản ghi rubric sau thao tác INSERT/SELECT.')
    return row[0]


def seed_rubric_v1(conn, tenant_id) -> dict:
    """Insert or resolve rubric v1.0 records for one tenant; caller owns transaction."""
    tenant_uuid = uuid.UUID(str(tenant_id))
    content_payload = {
        'rubric_key': RUBRIC_KEY,
        'revision': 1,
        'title': RUBRIC_TITLE,
        'criteria': [
            {**c, 'min_value': str(c['min_value']), 'max_value': str(c['max_value']),
             'weight': str(c['weight'])}
            for c in CRITERIA
        ],
        'levels': LEVELS,
        'rules': RULES,
    }
    content_hash = hashlib.sha256(
        json.dumps(content_payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    ).hexdigest()

    result = {'rubric_revision_id': None, 'criteria': {}, 'levels_inserted': 0, 'rules_inserted': 0}
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO rubric_revisions
                (tenant_id, rubric_key, revision, title, status, content_hash)
            VALUES (%s, %s, 1, %s, 'PUBLISHED', %s)
            ON CONFLICT DO NOTHING
            """,
            (str(tenant_uuid), RUBRIC_KEY, RUBRIC_TITLE, content_hash),
        )
        revision_id = _one(
            cur,
            """SELECT id FROM rubric_revisions
               WHERE tenant_id = %s AND rubric_key = %s AND revision = 1""",
            (str(tenant_uuid), RUBRIC_KEY),
        )
        result['rubric_revision_id'] = str(revision_id)

        criterion_ids = {}
        for criterion in CRITERIA:
            cur.execute(
                """
                INSERT INTO rubric_criteria
                    (tenant_id, rubric_revision_id, criterion_key, title, description,
                     min_value, max_value, weight, ordinal_position)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT DO NOTHING
                """,
                (
                    str(tenant_uuid), str(revision_id), criterion['criterion_key'],
                    criterion['title'], criterion['description'], criterion['min_value'],
                    criterion['max_value'], criterion['weight'], criterion['ordinal_position'],
                ),
            )
            criterion_id = _one(
                cur,
                """SELECT id FROM rubric_criteria
                   WHERE tenant_id = %s AND rubric_revision_id = %s AND criterion_key = %s""",
                (str(tenant_uuid), str(revision_id), criterion['criterion_key']),
            )
            criterion_ids[criterion['criterion_key']] = criterion_id
        result['criteria'] = {key: str(value) for key, value in criterion_ids.items()}

        for criterion_key, level_name, score_min, score_max, score_points, descriptor in LEVELS:
            cur.execute(
                """
                INSERT INTO rubric_levels
                    (tenant_id, criterion_id, rubric_revision_id, level_name,
                     score_min, score_max, score_points, descriptor, ordinal_position)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT DO NOTHING
                """,
                (
                    str(tenant_uuid), str(criterion_ids[criterion_key]), str(revision_id),
                    level_name, Decimal(score_min), Decimal(score_max), Decimal(score_points),
                    descriptor, ('EXCELLENT', 'GOOD', 'SATISFACTORY', 'NEEDS_IMPROVEMENT').index(level_name) + 1,
                ),
            )
            result['levels_inserted'] += cur.rowcount

        for rule_code, criterion_key, feature_type, threshold, parameters in RULES:
            cur.execute(
                """
                INSERT INTO observable_rules
                    (tenant_id, criterion_id, rubric_revision_id, level_id, rule_code,
                     feature_type, threshold_condition, parameters_json, rule_version)
                VALUES (%s, %s, %s, NULL, %s, %s, %s, %s, 'v1.0')
                ON CONFLICT DO NOTHING
                """,
                (
                    str(tenant_uuid), str(criterion_ids[criterion_key]), str(revision_id),
                    rule_code, feature_type, threshold, Json(parameters),
                ),
            )
            result['rules_inserted'] += cur.rowcount

    return result


def main() -> int:
    parser = argparse.ArgumentParser(description='Seed SEAP Rubric v1.0 for a tenant.')
    parser.add_argument('--tenant-id', required=True, help='Tenant UUID')
    parser.add_argument('--database-url', default=os.getenv('DATABASE_URL'), help='PostgreSQL URL (or DATABASE_URL)')
    args = parser.parse_args()

    if not args.database_url:
        parser.error('Cần --database-url hoặc biến môi trường DATABASE_URL.')

    try:
        uuid.UUID(args.tenant_id)
    except ValueError:
        parser.error('--tenant-id phải là UUID hợp lệ.')

    conn = None
    try:
        conn = psycopg2.connect(args.database_url)
        with conn:
            result = seed_rubric_v1(conn, args.tenant_id)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f'Rubric seed failed: {exc}', file=sys.stderr)
        return 1
    finally:
        if conn is not None:
            conn.close()


if __name__ == '__main__':
    raise SystemExit(main())
