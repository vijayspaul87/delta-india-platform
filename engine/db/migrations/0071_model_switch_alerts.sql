-- A switch to a smaller model is announced once (engine/common/modelswitch.py announce).
ALTER TABLE model_switches ADD COLUMN IF NOT EXISTS alerted BOOLEAN NOT NULL DEFAULT false;
