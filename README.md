# 주식 차트 GitHub 운영

1. 기존 저장소를 백업하고 ZIP 내부 파일을 저장소 루트에 복사합니다. 기존 data의 가격 JSON은 삭제하지 마세요. symbols.json은 기존 종목 목록과 병합하세요.
2. Settings → Secrets and variables → Actions에서 KIWOOM_APP_KEY, KIWOOM_SECRET_KEY를 등록합니다 (모의투자 키).
3. Settings → Pages → Source를 GitHub Actions로 지정합니다.
4. Actions → Stock Data Update → Run workflow. 기본 브랜치에서 실행하세요. 종목 코드 빈칸은 전체입니다.
5. 운영 권한 버튼은 GitHub 계정 인증을 사용하는 관리 페이지로 이동합니다. 별도 비밀번호 로그인이나 Cloudflare Worker는 포함되지 않습니다.

수집기는 기존 모의투자 API 및 전일까지의 데이터 수집 정책을 유지합니다. 평일 16:30 KST 예약은 당일 봉을 수집하지 않습니다. 분봉 조회는 기존 20페이지 제한이 있습니다. GitHub 실행 IP 허용 여부, API 데이터 재배포 권한, 브랜치 보호 및 Pages 권한을 확인하세요. 공개 사이트에는 데이터가 공개됩니다. 기존 가격 데이터는 이 ZIP에 포함되지 않습니다. API 및 실제 배포는 테스트하지 않았습니다. history_fdr.py는 별도 수동 실행용입니다.
