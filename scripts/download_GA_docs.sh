# You need to insert Cookie and User-Agent strings. Also pages changing provide by hands

curl -o doc_ids_page_1.json 'https://gostassistent.ru/api/document/search/listing?types=1%2C8&oks=71&page=1' \
  --compressed \
  -X POST \
  -H 'User-Agent: XXXXXX' \
  -H 'Accept: */*' \
  -H 'Accept-Language: en-US,en;q=0.9' \
  -H 'Accept-Encoding: gzip, deflate, br, zstd' \
  -H 'Referer: https://gostassistent.ru/catalog/search?types=1,8&oks=71' \
  -H 'sentry-trace: e9f314c6a7684e6e87f211afd0dd4b33-88c184cfd167a0de-0' \
  -H 'baggage: sentry-environment=production,sentry-release=local-1795779032173,sentry-public_key=5b11f6f27a9042aa97a875098efb2e2e,sentry-trace_id=e9f314c6a7684e6e87f211afd0dd4b33,sentry-sampled=false,sentry-sample_rand=0.574163820283069,sentry-sample_rate=0' \
  -H 'Origin: https://gostassistent.ru' \
  -H 'Connection: keep-alive' \
  -H 'Cookie: XXXXX' \
  -H 'Sec-Fetch-Dest: empty' \
  -H 'Sec-Fetch-Mode: cors' \
  -H 'Sec-Fetch-Site: same-origin' \
  -H 'Priority: u=4' \
  -H 'Content-Length: 0' \
  -H 'TE: trailers'