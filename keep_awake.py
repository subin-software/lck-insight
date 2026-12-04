"""배포된 앱이 잠들지 않게 깨우는 스크립트 (GitHub Actions에서 몇 시간마다 실행).

Streamlit Community Cloud는 한동안 방문자가 없으면 앱을 재운다. 단순 HTTP 요청은 방문으로 치지 않으므로
헤드리스 크롬(Selenium)으로 실제로 페이지를 열고, 잠든 화면이면 깨우기 버튼을 누른 뒤 앱이 뜰 때까지 기다린다.

사용: python keep_awake.py [앱 주소]
"""
import sys
import time

from selenium import webdriver
from selenium.webdriver.common.by import By

URL = sys.argv[1] if len(sys.argv) > 1 else "https://lck-insight.streamlit.app"
WAKE_TEXT = "get this app back up"


def main() -> int:
    opts = webdriver.ChromeOptions()
    for arg in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--window-size=1280,900"):
        opts.add_argument(arg)
    d = webdriver.Chrome(options=opts)
    try:
        d.get(URL)
        time.sleep(10)
        woke = False
        for b in d.find_elements(By.TAG_NAME, "button"):
            if WAKE_TEXT in b.text:
                b.click()
                woke = True
                print("잠든 앱 발견: 깨우기 버튼을 눌렀습니다.")
                break
        # 앱 화면(iframe 안의 제목)이 나타날 때까지 최대 5분 기다린다
        for _ in range(60):
            frames = d.find_elements(By.CSS_SELECTOR, "iframe[title=streamlitApp]")
            if frames:
                d.switch_to.frame(frames[0])
                if d.find_elements(By.CSS_SELECTOR, "h1"):
                    print(("깨운 뒤 " if woke else "") + "앱이 정상적으로 열렸습니다.")
                    time.sleep(15)          # 세션이 잠깐 유지되도록 머문다
                    return 0
                d.switch_to.default_content()
            time.sleep(5)
        print("앱 화면을 확인하지 못했습니다.")
        return 1
    finally:
        d.quit()


if __name__ == "__main__":
    sys.exit(main())
