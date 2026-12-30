-- The owner, 2026-12-30: 7m is the timeframe for entries, 3m is used nowhere.
-- Any bot that times its entries on 3m candles moves to 7m (state, size and the rest stay).
UPDATE strategies SET params = params || '{"ltf_minutes": 7}'::jsonb,
       description = replace(description, '3m', '7m')
 WHERE params->>'ltf_minutes' = '3';

-- The pullback alerts: the EMA lengths keep their values under names without a timeframe; the
-- trigger candle can't be shorter than 5 minutes any more.
UPDATE bot_config SET params =
       (params - 'entry_ema_3m' - 'filter_ema_5m' - 'trigger_minutes')
       || jsonb_strip_nulls(jsonb_build_object(
            'entry_ema', params->'entry_ema_3m',
            'filter_ema', params->'filter_ema_5m',
            'trigger_minutes', CASE WHEN (params->>'trigger_minutes')::int >= 5
                                    THEN params->'trigger_minutes' ELSE to_jsonb(7) END))
 WHERE params ?| array['entry_ema_3m', 'filter_ema_5m', 'trigger_minutes'];
