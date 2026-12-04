-- Replace the three validated literals through export_price_monitor.py.
SET TRANSACTION ISOLATION LEVEL REPEATABLE READ;
START TRANSACTION READ ONLY;
SELECT JSON_OBJECT(
    'source', 't_goods_price_monitor', 'raw_row_id', id,
    'day', day_dt, 'hour', `day_hour`, 'category', category,
    'brand', brand, 'model', model, 'model_code', model_code, 'hx_model', hx_model,
    'platform', platform, 'shop', shop_name, 'goods_id', goods_id, 'platform_sku_id', sku_id,
    'page_price', page_price, 'low_hand_price', low_hand_price,
    'stock', is_in_stock, 'listing', link_on_off, 'promotion', goods_promotion,
    'shop_discounts', shop_discounts, 'platform_discounts', plat_discounts,
    'collected_at', insert_time
)
FROM t_goods_price_monitor
WHERE category = __CATEGORY__ AND day_dt >= __START__ AND day_dt < __END__
ORDER BY id;
SELECT JSON_OBJECT(
    'source', 't_daily_checker_data', 'raw_row_id', id,
    'day', day_dt, 'hour', `day_hour`, 'category', category,
    'brand', brand, 'model', model, 'model_code', model_code,
    'platform', platform, 'shop', shop_name, 'goods_id', goods_id, 'platform_sku_id', sku_id,
    'page_price', page_price, 'low_hand_price', low_hand_price,
    'search_word', search_word, 'search_rank', `rank`,
    'collected_at', insert_time
)
FROM t_daily_checker_data
WHERE category = __CATEGORY__ AND day_dt >= __START__ AND day_dt < __END__
ORDER BY id;
COMMIT;
