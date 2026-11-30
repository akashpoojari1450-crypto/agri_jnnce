# API reference

Base URL `http://localhost:5000/api`. Auth: `Authorization: Bearer <JWT>` (SSE stream uses `?token=`). Errors: `{"error": "..."}`.

| Method & path | Role | Purpose |
|---|---|---|
| GET /config | public | languages, crops, districts, mode flags |
| POST /auth/farmer/otp `{mobile}` | public | send OTP (returned as `demo_otp` when DEMO_MODE=1) |
| POST /auth/farmer/verify `{mobile,otp,name,district,...}` | public | verify OTP, free registration, returns JWT |
| POST /auth/buyer/register | public | buyer sign-up (password) |
| POST /auth/login `{login,password}` | buyer/admin | login |
| GET/PUT /me | any | profile (completing profile earns points) |
| POST /listings | farmer | create listing (photo as data URL) |
| GET /listings, /listings/{id} | any | search/filter; detail with live bid board (buyers see anonymised depth) |
| POST /listings/{id}/cancel | farmer | cancel; releases held bids |
| POST /listings/{id}/bids `{price,quantity}` | buyer | place/raise bid; needs available wallet funds (402 otherwise) |
| POST /bids/{id}/withdraw, /reject, /accept | buyer/farmer | accept = atomic debit + transaction + points |
| GET /my/bids | buyer | bids with held funds |
| GET /transactions, /transactions/{id}/receipt | farmer/buyer | history, receipt `AC-YYYYMMDD-NNNNN` |
| POST /transactions/{id}/status, /cancel | farmer/buyer | dispatch/deliver; cancel before dispatch refunds |
| GET /wallet | buyer | balance, held, available, history |
| POST /wallet/topup/init, /sandbox-gateway/pay, /wallet/topup/confirm | buyer | sandbox payment (HMAC-signed, replay -> 409). Declined: UPI `fail@test`, card `4000000000000002` |
| GET /rewards | farmer | points, ledger |
| GET /products, /products/compare, /products/recommend | any | equipment marketplace |
| POST /orders, GET /orders | farmer | buy with sponsor discount + points (max 30%) |
| GET /market/prices, /history, /forecast, /recommend, /overview | any | price intelligence |
| POST /agent/chat `{message,language}` | any | AI agent (Claude tool-use or offline) |
| POST /i18n/translate `{lang,strings}` | any | Claude translation, cached in SQLite |
| GET /notifications, POST /notifications/read, GET /stream | any | notifications + SSE live events |
| GET /admin/stats, /users, /listings, /bids, /transactions, /orders; POST /admin/users/{id}/{verify\|suspend}, /admin/orders/{id}/status | admin | admin dashboard |
| POST /sensor/ingest `{ph,moisture?,temperature?}` + header `X-Device-Key` | ESP32 | store a pH reading (no JWT) |
| POST /sensor/manual, GET /sensor/latest | farmer | typed reading; latest + history + device key |
| GET /advisor/crops?ph= | farmer | crop fit ranking, amendment, fertilizer cards |
| POST /advisor/leaf `{image,pixels,ratios,crop,ph}` | farmer | crop/fruit/vegetable photo -> crop, problem, fertilizer plan (`image` = JPEG data URL, `pixels` = base64 raw 224x224 RGB) |
| GET /prices/online?product= | farmer | live shop prices via SerpAPI (`configured:false` without `SERPAPI_KEY`) |
| GET /stores/nearby?lat=&lng= | farmer | nearest district + demo stores (real shops are fetched in the browser from OpenStreetMap) |
