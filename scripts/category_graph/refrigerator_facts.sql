-- psql -XqAt -v ON_ERROR_STOP=1 -v period=2026-10 -f refrigerator_facts.sql
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
WITH descriptions AS (
    SELECT p.*, to_jsonb(p) AS fields
    FROM public.model_point_comparison p
    WHERE p.category = '冰箱' AND p.data_period = :'period'
), trades AS (
    SELECT f.model_code, f.channel_type AS channel,
           count(*) AS raw_rows, array_agg(f.id ORDER BY f.id) AS raw_row_ids,
           CASE WHEN count(f.sale_num) = count(*) THEN sum(f.sale_num) END AS quantity,
           CASE WHEN count(f.sale_amt) = count(*) THEN sum(f.sale_amt) END AS amount
    FROM public.bx_online_monthly_fact f
    WHERE f.dt_year = split_part(:'period', '-', 1)
      AND lpad(f.dt_month, 2, '0') = split_part(:'period', '-', 2)
      AND EXISTS (SELECT 1 FROM descriptions p WHERE p.model_code = f.model_code)
    GROUP BY f.model_code, f.channel_type
)
SELECT jsonb_build_object(
    'category_code', 'REFRIGERATOR', 'project_id', 'catforge', 'period', :'period',
    'sku', p.model_code, 'model', p.model_name, 'brand', p.brand,
    'source', 'public.model_point_comparison', 'raw_row_id', p.id,
    'source_updated_at', p.updated_at,
    'parameters', to_jsonb(d), 'parameter_source', 'public.bx_dim',
    'slots', (SELECT jsonb_agg(jsonb_build_object(
        'slot', n, 'tag', p.fields->>('slot'||n||'_tag'),
        'title', p.fields->>('slot'||n||'_title'), 'description', p.fields->>('slot'||n||'_desc')
    ) ORDER BY n) FROM generate_series(1,13) AS n),
    'trade_source', 'public.bx_online_monthly_fact',
    'trades', coalesce((SELECT jsonb_agg(to_jsonb(t) ORDER BY t.channel) FROM trades t
                        WHERE t.model_code = p.model_code), '[]'::jsonb)
)
FROM descriptions p LEFT JOIN public.bx_dim d ON d.model_code = p.model_code
ORDER BY p.model_code, p.id;
COMMIT;
