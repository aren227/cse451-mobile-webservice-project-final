# 인물 에셋 생성 프롬프트 시트

생성 순서: priority 1 → 2 → 3. 각 인물마다
1. **이미지 생성**: 아래 프롬프트로 2~4장 생성 → 레이블과 가장 잘 맞는 1장을 `asset-gen/raw/images/<pid>.png`로 저장
2. **image-to-3D**: 그 이미지를 Tripo/Meshy에 업로드 → 3D 생성(**리깅 불필요**, 정적 메시) → GLB로 `asset-gen/raw/models/<pid>.glb` 저장
3. 생성 결과의 옷 색·종류가 레이블과 다르면 `persons.json`을 실제 결과에 맞게 수정

공통 권장 설정: 삼각형 30k 이하(저폴리 옵션 있으면 선택), 텍스처 1024~2048, 내보내기 GLB(텍스처 포함). FBX/OBJ만 되면 그것도 가능.

## P01 · priority 1 · target
레이블: 남성 / 노년(60대+) / 상의 회색 패딩 / 하의 검정 긴바지 / 지팡이

```text
full-body front view of a single East Asian 75-year-old man, wearing a gray padded jacket and black pants, holding/carrying a cane, gray hair, slightly hunched posture, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P02 · priority 1 · hard_negative
레이블: 남성 / 노년(60대+) / 상의 회색 패딩 / 하의 파랑 청바지

```text
full-body front view of a single East Asian 75-year-old man, wearing a gray padded jacket and blue jeans, gray hair, slightly hunched posture, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P03 · priority 1 · hard_negative
레이블: 남성 / 노년(60대+) / 상의 회색 패딩 / 하의 검정 긴바지

```text
full-body front view of a single East Asian 75-year-old man, wearing a gray padded jacket and black pants, gray hair, slightly hunched posture, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P04 · priority 1 · hard_negative
레이블: 여성 / 노년(60대+) / 상의 회색 코트 / 하의 검정 긴바지 / 지팡이

```text
full-body front view of a single East Asian 75-year-old woman, wearing a gray coat and black pants, holding/carrying a cane, gray hair, slightly hunched posture, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P05 · priority 1 · hard_negative
레이블: 남성 / 중년(40~50대) / 상의 회색 패딩 / 하의 검정 긴바지

```text
full-body front view of a single East Asian 50-year-old man, wearing a gray padded jacket and black pants, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P06 · priority 1 · hard_negative
레이블: 남성 / 노년(60대+) / 상의 남색 패딩 / 하의 검정 긴바지 / 지팡이

```text
full-body front view of a single East Asian 75-year-old man, wearing a navy padded jacket and black pants, holding/carrying a cane, gray hair, slightly hunched posture, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P07 · priority 1 · normal
레이블: 여성 / 청년(20~30대) / 상의 분홍 후드티 / 하의 파랑 청바지 / 백팩

```text
full-body front view of a single East Asian 25-year-old woman, wearing a pink hoodie and blue jeans, holding/carrying a backpack, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P08 · priority 1 · normal
레이블: 남성 / 청년(20~30대) / 상의 검정 재킷·점퍼 / 하의 검정 긴바지

```text
full-body front view of a single East Asian 25-year-old man, wearing a black jacket and black pants, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P09 · priority 1 · normal
레이블: 여성 / 중년(40~50대) / 상의 베이지 코트 / 하의 검정 긴바지 / 핸드백

```text
full-body front view of a single East Asian 50-year-old woman, wearing a beige coat and black pants, holding/carrying a handbag, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P10 · priority 1 · normal
레이블: 남성 / 아동 / 상의 빨강 패딩 / 하의 남색 긴바지 / 털모자, 백팩

```text
full-body front view of a single East Asian 8-year-old boy, wearing a red padded jacket and navy pants and a beanie, holding/carrying a backpack, child body proportions, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P11 · priority 1 · normal
레이블: 남성 / 노년(60대+) / 상의 갈색 재킷·점퍼 / 하의 베이지 긴바지 / 야구모자, 지팡이

```text
full-body front view of a single East Asian 75-year-old man, wearing a brown jacket and beige pants and a cap, holding/carrying a cane, gray hair, slightly hunched posture, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P12 · priority 1 · normal
레이블: 남성 / 청년(20~30대) / 상의 회색 후드티 / 하의 검정 긴바지 / 백팩

```text
full-body front view of a single East Asian 25-year-old man, wearing a gray hoodie and black pants, holding/carrying a backpack, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P13 · priority 1 · normal
레이블: 여성 / 중년(40~50대) / 상의 흰색 패딩 / 하의 검정 긴바지 / 숄더백·크로스백

```text
full-body front view of a single East Asian 50-year-old woman, wearing a white padded jacket and black pants, holding/carrying a shoulder bag, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P14 · priority 1 · normal
레이블: 남성 / 중년(40~50대) / 상의 검정 패딩 / 하의 파랑 청바지 / 털모자

```text
full-body front view of a single East Asian 50-year-old man, wearing a black padded jacket and blue jeans and a beanie, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P15 · priority 1 · normal
레이블: 여성 / 청년(20~30대) / 상의 검정 코트 / 하의 검정 치마 / 핸드백

```text
full-body front view of a single East Asian 25-year-old woman, wearing a black coat and a black skirt, holding/carrying a handbag, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P16 · priority 1 · normal
레이블: 여성 / 노년(60대+) / 상의 빨강 패딩 / 하의 검정 긴바지 / 털모자, 핸드백

```text
full-body front view of a single East Asian 75-year-old woman, wearing a red padded jacket and black pants and a beanie, holding/carrying a handbag, gray hair, slightly hunched posture, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P17 · priority 2 · normal
레이블: 여성 / 아동 / 상의 노랑 패딩 / 하의 남색 치마 / 백팩

```text
full-body front view of a single East Asian 8-year-old girl, wearing a yellow padded jacket and a navy skirt, holding/carrying a backpack, child body proportions, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P18 · priority 2 · normal
레이블: 여성 / 노년(60대+) / 상의 보라 가디건 / 하의 회색 긴바지 / 중절모·벙거지

```text
full-body front view of a single East Asian 75-year-old woman, wearing a purple cardigan and gray pants and a hat, gray hair, slightly hunched posture, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P19 · priority 2 · normal
레이블: 남성 / 중년(40~50대) / 상의 흰색 셔츠 / 하의 남색 긴바지 / 숄더백·크로스백

```text
full-body front view of a single East Asian 50-year-old man, wearing a white shirt and navy pants, holding/carrying a shoulder bag, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P20 · priority 2 · normal
레이블: 여성 / 청년(20~30대) / 상의 초록 재킷·점퍼 / 하의 파랑 청바지 / 야구모자, 숄더백·크로스백

```text
full-body front view of a single East Asian 25-year-old woman, wearing a green jacket and blue jeans and a cap, holding/carrying a shoulder bag, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P21 · priority 2 · normal
레이블: 남성 / 청년(20~30대) / 상의 남색 코트 / 하의 회색 긴바지 / 캐리어

```text
full-body front view of a single East Asian 25-year-old man, wearing a navy coat and gray pants, holding/carrying a suitcase, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P22 · priority 2 · normal
레이블: 남성 / 중년(40~50대) / 상의 회색 코트 / 하의 검정 긴바지 / 숄더백·크로스백, 우산

```text
full-body front view of a single East Asian 50-year-old man, wearing a gray coat and black pants, holding/carrying a shoulder bag and an umbrella, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P23 · priority 2 · normal
레이블: 남성 / 노년(60대+) / 상의 검정 패딩 / 하의 회색 긴바지 / 야구모자

```text
full-body front view of a single East Asian 75-year-old man, wearing a black padded jacket and gray pants and a cap, gray hair, slightly hunched posture, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P24 · priority 2 · normal
레이블: 여성 / 청년(20~30대) / 상의 보라 패딩 / 하의 검정 긴바지 / 백팩

```text
full-body front view of a single East Asian 25-year-old woman, wearing a purple padded jacket and black pants, holding/carrying a backpack, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P25 · priority 3 · normal
레이블: 여성 / 중년(40~50대) / 상의 베이지 가디건 / 하의 갈색 치마 / 핸드백

```text
full-body front view of a single East Asian 50-year-old woman, wearing a beige cardigan and a brown skirt, holding/carrying a handbag, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P26 · priority 3 · normal
레이블: 남성 / 청년(20~30대) / 상의 파랑 재킷·점퍼 / 하의 검정 긴바지 / 야구모자, 숄더백·크로스백

```text
full-body front view of a single East Asian 25-year-old man, wearing a blue jacket and black pants and a cap, holding/carrying a shoulder bag, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P27 · priority 3 · normal
레이블: 여성 / 청년(20~30대) / 상의 노랑 티셔츠 / 하의 파랑 청바지 / 백팩

```text
full-body front view of a single East Asian 25-year-old woman, wearing a yellow t-shirt and blue jeans, holding/carrying a backpack, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```

## P28 · priority 3 · normal
레이블: 남성 / 청년(20~30대) / 상의 주황 후드티 / 하의 검정 반바지 / 야구모자

```text
full-body front view of a single East Asian 25-year-old man, wearing a orange hoodie and black shorts and a cap, standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart, plain white background, even studio lighting, no shadow, realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text, whole body visible from head to shoes, centered
```
