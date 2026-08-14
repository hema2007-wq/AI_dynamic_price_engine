# Raw data directory

Place the Rossmann Store Sales Kaggle dataset here:

- `train.csv`
- `store.csv`

These are gitignored (size + Kaggle license) and are not committed. Download
from https://www.kaggle.com/c/rossmann-store-sales/data, then run:

```
cd backend
python -m app
```

Tests do not depend on this directory -- they run against the small
hand-written fixture at `backend/tests/fixtures/`.
