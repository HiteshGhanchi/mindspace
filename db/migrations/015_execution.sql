-- M5: remember which Step Functions execution analysed an attempt (for the progress page link)
ALTER TABLE attempt ADD COLUMN IF NOT EXISTS analysis_execution text;
