# Apps Script 백엔드 (선택 · 구글 드라이브 연동 + ✨ 리캡) — v3.0

여행 기록을 스프레드시트에, 사진을 드라이브 폴더에 보관하고 싶을 때만 쓰는 부품입니다.
**넣지 않아도 앱은 지금처럼 이 기기(IndexedDB)에만 저장하며 그대로 동작합니다.**

## 준비물

- 구글 드라이브에 비공개 폴더 `[비공개] 여행 사진 지도` (그 안에 `사진` 폴더)
- 그 안의 스프레드시트 `[비공개] 여행 사진 지도 데이터`
  - `여행기록` : `id | regionCode | regionName | date | title | memo | coverPhotoId | createdAt | tags`
    - **v2.1부터 `tags` 열이 추가**됩니다. 기존 8열 시트는 스크립트가 처음 읽을 때 `tags` 머리글을 오른쪽 끝에 자동으로 붙이고,
      기존 데이터는 그대로 둡니다(빈 칸 = 태그 없음).
  - `사진` : `photoId | tripId | regionCode | driveFileId | fileName | mimeType | isCover | order | createdAt`
  - `지역` : `regionCode | regionName | coverPhotoId | updatedAt` — 지역의 **지도 대표 사진**
  - `설정` : `key | value` (자동 기록용)
  - **v3.0 리캡 탭** (처음 `recapList` 를 받을 때 자동 생성, 기존 탭은 그대로)
    - `recap_trips` : `id | start | end | days | region | places | km | straightKm | photos | memo | createdAt | updatedAt`
      (`places` 는 `경기도 부천시|서울특별시` 처럼 `|` 로 이은 전체 지명)
    - `recap_places` : `full | short | prov | region | x | y | days | lab | dx | dy | an | origin` (`origin=TRUE` 행이 출발 거점)
    - `recap_years` : `year | dwl | span | photos` (기록 확인일·그해 일수·사진 총수 보충값)
- 스프레드시트 ID, `사진` 폴더 ID

> 이 저장소의 `Code.gs`에는 ID 자리표시자(`YOUR_SPREADSHEET_ID`, `YOUR_PHOTO_FOLDER_ID`)와 `SECRET = ""`만 있습니다.
> 실제 ID·토큰이 채워진 파일은 공개 저장소 밖에만 두고, 절대 커밋하지 마세요.

## 설치

1. <https://script.google.com/> → **새 프로젝트**
2. `Code.gs` 내용을 통째로 붙여넣고, 맨 위의 두 ID를 실제 값으로 바꿉니다.
3. (선택) 보안을 강화하려면 `var SECRET = "..."` 에 나만의 토큰을 넣습니다.
   비워 두면 예전처럼 웹앱 주소만으로 동작합니다.
4. **배포 → 새 배포 → 유형: 웹 앱**
   - 설명: `여행 사진 지도 v2.1`
   - 다음 사용자로 실행: **나**
   - 액세스 권한: **모든 사용자**
5. 나온 웹 앱 주소(`…/exec`)를 앱의 `⋯` → **☁️ 구글 드라이브 연동**에 붙여넣습니다.
   `SECRET` 을 넣었다면 같은 값을 **비밀 토큰** 칸에도 넣고 **연결 테스트** → **이 기기 기록·사진 모두 올리기**.

### 이미 쓰고 있었다면 (v3.0 재배포)

1. 기존 Apps Script 프로젝트를 열고, 맨 위의 **설정값(`SPREADSHEET_ID` · `PHOTO_FOLDER_ID` · `SECRET`)은 그대로 둔 채** `Code.gs` 본문만 이 저장소의 새 `Code.gs` 로 바꿔 저장합니다.
   (저장소의 `Code.gs` 는 자리표시자 템플릿이라 통째로 붙여넣으면 설정값이 덮어써집니다 — 꼭 기존 값 유지)
2. **배포 → 배포 관리 → 수정(연필) → 버전: 새 버전 → 배포**.
   (`/exec` 주소는 그대로라 앱 설정·`#s=` 링크를 다시 넣을 필요가 없습니다.)
3. 앱의 ✨ 리캡 탭에서 **🔄 시트에서 새로고침**을 눌러 리캡 데이터가 뜨는지 확인합니다.
   연결 테스트(`ping`)의 `version` 이 `3.0`, `recapTrips` 가 리캡 여행 수인지 보면 확실합니다.

## API (앱이 부르는 것)

| action | 설명 |
| --- | --- |
| `ping` | 연결 확인(시트 이름, 기록·사진·지역 수, 사진 폴더 접근 여부) |
| `list` | `여행기록`(태그 포함) + `사진` + `지역` 메타데이터 전체 |
| `photo` `id=driveFileId` `pid=photoId` `size=thumb` | 사진을 base64 data URL 로 반환(파일을 공개하지 않음) |
| `saveTrip` | 여행 기록 추가/수정 (id 기준 upsert, `tags` 배열 또는 `가족,캠핑` 문자열) |
| `uploadPhoto` | base64 이미지 → `사진` 폴더 저장 + `사진` 시트 행 추가 |
| `setTripCover` | **일기(여행 기록)** 의 대표 사진 |
| `setRegionCover` | **지도** 에 칠할 지역 대표 사진 |
| `deletePhoto` / `deleteTrip` | 시트 행 삭제 + 드라이브 파일 휴지통 이동 |
| `recapList` | 리캡 데이터(`origin`·`places`·`trips`·`years`) 반환 (v3.0) |
| `recapSaveTrip` | 리캡 여행 추가/수정(id 기준 upsert, `place`·`origin` 을 함께 보내면 장소도 저장) (v3.0) |
| `recapSavePlace` | 리캡 장소 추가/수정(`full` 기준 upsert) (v3.0) |
| `recapDeleteTrip` | 리캡 여행 한 건 삭제 (v3.0) |
| `recapImport` | `mode: 'replace'\|'merge'` 로 리캡 세 탭을 통째로 갈아 끼우거나 합치기 (v3.0) |

## 동작 규칙

- 사진 파일은 `<photoId>.jpg`, 썸네일은 `<photoId>_thumb.jpg` 이름으로 저장합니다.
  사람이 읽을 원래 이름은 `사진` 시트의 `fileName` 열에 남습니다.
- 지역의 **지도 대표 사진**은 그 지역의 첫 사진일 때만 자동으로 정해지고,
  이후 새 여행을 남겨도 덮어쓰지 않습니다(사용자가 `🗺️ 지도 대표`로 직접 바꿀 수 있음).
- 사진·기록을 지워 지도 대표 사진이 사라지면 같은 지역의 남은 사진으로 다시 잡습니다.
- `tags` 는 `#` 을 빼고 최대 10개까지, 쉼표로 이어 한 칸에 저장합니다.

## 보안

- 스크립트는 비공개 시트와 폴더에만 접근하고, 파일 공유 설정을 바꾸지 않습니다.
- 사진은 웹앱 주소를 아는 사람만 열 수 있는 통로로 내려갑니다. **웹앱 주소는 비밀번호처럼** 다루세요.
  (앱은 주소를 기기 브라우저에만 저장하고, 공개 저장소·SNS에는 절대 올리지 않습니다.)
- `SECRET` 을 설정하면 `doPost` 로 오는 모든 요청(그리고 `doGet` 의 조회 요청)에
  앱이 보내는 `token` 값이 필요합니다. 앱은 토큰을 **이 기기 브라우저(localStorage)에만** 저장하며,
  `#s=` 공유 링크에 넣을 때는 주소를 아는 사람이 토큰도 함께 갖게 되므로 링크 관리에 주의하세요.
