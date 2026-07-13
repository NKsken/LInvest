import pandas as pd
import numpy as np
import threading
import asyncio
import glob
import os
import json
import ollama
from News import NewsManager
from KIS_API import KISApi
from list import list_request
from LInvestModule.Printer import Print
from LInvestModule.DataFrameRequest import Request
from LInvestModule.News_Collecter import NewsCollector
from flask import Flask, render_template, redirect, url_for, request, jsonify
from flask_socketio import SocketIO, emit, join_room, leave_room

news_manager = NewsManager()
req = Request()
app = Flask(__name__, template_folder='LInvestFrontend', static_folder='LInvestStatic')
krx_list = list_request()
pred = Print()
news_collecter = NewsCollector()
kis = KISApi()
socketio = SocketIO(app, cors_allowed_origins = "*")

active_threads = {}
multi_codes = set()

# 주식 데이터
STOCK_DATA = krx_list.load()

# 메인 페이지
@app.route('/')
def index():
    return render_template('index.html', 
                           stock_names=STOCK_DATA)

# 검색창
@app.route('/search')
def search():
    query = request.args.get('query', '').strip()
    # 종목명인지 코드(숫자 6자리)인지 판별
    if query in STOCK_DATA:
        code = STOCK_DATA[query]
    elif query.isdigit() and len(query) == 6:
        code = query
    else:
        return redirect(url_for('index'))
    return redirect(f'/code/{code}')

# 주가/예측 창 (첫 접속용)
@app.route('/code/<code_tag>')
def stock_page(code_tag):
    stock_name = next((k for k, v in STOCK_DATA.items() if v == code_tag), "알 수 없는 종목")

    page = request.args.get('page', 1, type=int)
    display_count = 5
    start_index = ((page - 1) * display_count) + 1

    # 첫 로딩 시 보여줄 뉴스 데이터 가져오기
    news_data = news_manager.get_stock_news(stock_name, display_count=display_count, start_index=start_index)
    
    # 주가 불러오기
    now_price = "0"
    prdy_vrss = "0"
    prdy_ctrt = "0.00"
    past_price = "0"
    
    try:
        # 처음 접속 시점에만 REST API로 현재가 정보를 가져옴
        price_info = kis.get_current_price(code_tag) 
        print("KIS 응답 데이터:", price_info) # 디버깅용 출력
        
        if price_info:
            # 1. KIS_API가 제공하는 정확한 키명('current_price', 'change_amt')으로 숫자 추출
            raw_current = int(price_info['current_price'])
            raw_diff = int(price_info['change_amt'])
            prdy_ctrt = price_info['change_rate']
            
            # 2. 화면 표시용 콤마 포맷팅 변환
            now_price = format(raw_current, ',')
            prdy_vrss = format(raw_diff, ',')
            
            # 3. [핵심] 전일 종가(past_price) 역산 로직
            # 등락률이 마이너스(-)로 시작하면 어제보다 떨어진 것이므로 [어제 종가 = 오늘 현재가 + 등락액]
            if prdy_ctrt.startswith('-'):
                raw_past = raw_current + raw_diff
            else:
                # 보합이거나 상승한 것이므로 [어제 종가 = 오늘 현재가 - 등락액]
                raw_past = raw_current - raw_diff
                
            # 역산한 전일 종가를 콤마 포맷팅하여 대입
            past_price = format(raw_past, ',')
            
    except Exception as e:
        print(f"초기 로딩 실패 (오류 발생): {e}")
    
    return render_template('stock.html', 
                            code=code_tag,
                            stock_names=STOCK_DATA,
                            code_value=stock_name,
                            news_list=news_data.get('items', []),
                            now_price=now_price,
                            prdy_ctrt=prdy_ctrt,
                            prdy_vrss=prdy_vrss,
                            past_price=past_price,
                            current_page=page)

# app.py 의 차트 조회 라우트 변경
@app.route('/api/chart/<code>')
def get_chart_data(code):
    try:
        chart_data = kis.get_daily_chart_data(code)
        # 리스트 자체를 바로 리턴해 프론트에서 가공 없이 파싱하게 유도
        return jsonify(chart_data)
    except Exception as e:
        print(f"차트 API 내부 에러 발생: {e}")
        return jsonify([]), 500

def background_price_update(code):
    # 클라이언트에 데이터를 전송할 콜백 함수 정의
    def handle_ws_data(c, price, change, rate):
        # [수정] 가격과 대비 금액에 천 단위 콤마(,) 추가
        try:
            if '.' in str(price):
                formatted_price = format(float(price), ',')
            else:
                formatted_price = format(int(price), ',')
                
            if '.' in str(change):
                formatted_change = format(float(change), ',')
            else:
                formatted_change = format(int(change), ',')
        except (ValueError, TypeError):
            formatted_price = price
            formatted_change = change

        socketio.emit('price_update', {
            'code': c,
            'current': formatted_price, # 콤마가 포함된 가격
            'diff': formatted_change,   # 콤마가 포함된 대비 금액
            'rate': rate
        }, room=c)

    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(kis.connect_stock_socket(code, handle_ws_data))
    except Exception as e:
        print(f"[{code}] 웹소켓 연동 오류 상세: {e}")
    finally:
        loop.close()

@socketio.on('join')
def on_join(data):
    code = data['code']

    if not code: return
    join_room(code)    
    
    # 해당 종목에 대한 스레드가 이미 실행 중인지 확인
    if code in active_threads and active_threads[code].is_alive():
        print(f"[{code}] 이미 데이터 수집 스레드가 실행 중입니다.")
        return 

    # 실행 중이 아닐 때만 새 스레드 생성
    thread = threading.Thread(target=background_price_update, args=(code,))
    thread.daemon = True
    active_threads[code] = thread
    thread.start()
    
@socketio.on('join_all')
def on_join_all(data):
    global multi_codes
    codes = data.get('codes', [])
    if not codes: return
    
    new_codes = []
    # 소켓 룸에는 각각 입장시킵니다. (데이터를 따로 뿌려주기 위함)
    for code in codes:
        join_room(code)
        if code not in multi_codes:
            new_codes.append(code)
            multi_codes.add(code)
        
    thread_name = "multi_stock_thread"
    
    # 이미 다중 종목 스레드가 실행 중이면 새로 만들지 않고 동적 구독(add_subscriptions) 처리
    if thread_name in active_threads and active_threads[thread_name].is_alive():
        print("이미 다중 종목 실시간 스레드가 실행 중입니다. 새로운 종목을 추가 구독합니다.")
        if new_codes:
            kis.add_subscriptions(new_codes)
        return

    # 다중 종목을 처리할 새로운 스레드 시작 (전체 multi_codes 기준)
    thread = threading.Thread(target=background_multi_price_update, args=(list(multi_codes),))
    thread.daemon = True
    active_threads[thread_name] = thread
    thread.start()
    print(f"다중 실시간 수집 시작: {list(multi_codes)}")

def background_multi_price_update(codes):
    # KIS_API에서 데이터를 받으면 해당 종목(c)의 룸으로 전송
    def handle_ws_data(c, price, change, rate):
        # [수정] 가격과 대비 금액에 천 단위 콤마(,) 추가
        try:
            if '.' in str(price):
                formatted_price = format(float(price), ',')
            else:
                formatted_price = format(int(price), ',')
                
            if '.' in str(change):
                formatted_change = format(float(change), ',')
            else:
                formatted_change = format(int(change), ',')
        except (ValueError, TypeError):
            formatted_price = price
            formatted_change = change

        socketio.emit('price_update', {
            'code': c,
            'current': formatted_price, # 콤마가 포함된 가격
            'diff': formatted_change,   # 콤마가 포함된 대비 금액
            'rate': rate
        }, room=c)

    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(kis.connect_multiple_stock_socket(codes, handle_ws_data))
    except Exception as e:
        print(f"다중 웹소켓 연동 오류: {e}")

@socketio.on('leave')
def handle_leave(data):
    code = data.get('code')
    if code:
        leave_room(code)
        if code in active_threads:
            active_threads.pop(code)

# 뉴스 수집 버튼
@app.route('/code/api/analyze-news', methods=['POST'])
def news_collect():
    data = request.get_json()
    stock_code = data.get('code')

    if not stock_code:
        return jsonify({
            "status":"error",
            "message":"종목 코드가 없습니다."
        }), 400
    # 종목 코드가 없으면 오류 메세지와 함께 400 에러 Return
    try:
        news_collecter.auto_analyze_stock(code = stock_code)
        return jsonify({
            "status":"success",
            "message":"뉴스 분석이 완료되었습니다."
        }), 200
    except Exception as e:
        return jsonify({
            "status":"error",
            "message":f"오류 발생! {str(e)}"
        }), 500

@app.route('/predict', methods=['POST'])
def predict():
    data = request.get_json(silent=True) or {}
    stock_code = data.get('code')

    if not stock_code:
        return jsonify({
            "status": "invalidRequest",
            "text": "종목 코드가 없습니다.",
            "diff": 0
        }), 400

    try:
        # AI 예측 실행
        diff = pred.Predict(code=stock_code)

        # 1. 넘파이 배열인 경우 처리
        if isinstance(diff, np.ndarray):
            if diff.size == 0:
                return jsonify({
                    "status": "error",
                    "text": "예측 결과 데이터가 없습니다.",
                    "diff": 0
                }), 500
            # 넘파이 배열을 파이썬 float으로 변환
            diff_value = float(diff.flatten()[0])

        # 2. 결과가 NaN(학습 부족 등)인 경우 처리
        elif pd.isna(diff):
            return jsonify({
                "status": "outOfDate",
                "text": "학습 모델이 최신이 아닙니다.",
                "diff": 0
            })

        # 3. 그 외 일반 수치형인 경우
        else:
            diff_value = float(diff)

        print(diff_value)

        # 최종 성공 응답 (반드시 변환된 diff_value를 보낼 것)
        return jsonify({
            "status": "success",
            "text": "분석 완료",
            "diff": diff_value  # [중요] 넘파이 객체가 아닌 일반 숫자를 전달
        })

    except Exception as e:
        # 서버 내부에서 에러가 나면 "분석 중" 텍스트를 에러 메시지로 교체해줌
        print(f"Predict Error: {str(e)}")
        return jsonify({
            "status": "error",
            "text": f"예측 중 오류 발생: {str(e)}",
            "diff": 0
        }), 500

@app.route('/api/news')
def get_news_api():
    # 1. URL 파라미터 읽기
    code_tag = request.args.get('code')
    page = request.args.get('page', 1, type=int)
    
    # 2. 종목명 매칭 (STOCK_DATA는 전역변수여야 함)
    stock_name = next((k for k, v in STOCK_DATA.items() if v == code_tag), None)
    
    if not stock_name:
        return jsonify({"success": False, "message": "종목을 찾을 수 없습니다."}), 404

    display_count = 5
    start_index = ((page - 1) * display_count) + 1

    try:
        # 3. NewsManager 호출
        news_data = news_manager.get_stock_news(stock_name, display_count=display_count, start_index=start_index)
        
        # 4. JSON으로 반환
        return jsonify({
            "success": True,
            "news_list": news_data.get('items', []),
            "current_page": page
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500
    
# 관심종목
@app.route('/api/wishlist-info', methods=['POST'])
def get_wishlist_info():
    data = request.get_json()
    codes = data.get('codes', [])
    
    result = []
    for code in codes:
            name = next((k for k, v in STOCK_DATA.items() if v == code), code)
            price_info = kis.get_current_price(code)
            if price_info:
                # format(..., ',') 만 사용해서 숫자와 콤마만 남깁니다. ("원" 제거)
                price = format(int(price_info['current_price']), ',')
                change_rate = price_info['change_rate']
            else:
                price = "0"
                change_rate = "0.00"
            
            result.append({
                'code': code,
                'name': name,
                'price': price,        # "199,000" 형태로 들어감
                'change_rate': change_rate
        })
    return jsonify(result)

@app.route('/api/predict_reason/<code>', methods=['GET'])
def get_predict_reason(code):
    # 1. 해당 종목의 가장 최근 뉴스 분석 결과 파일 찾기
    search_pattern = f"LInvestModule/News/{code}_analyzeresult_*.json"
    files = glob.glob(search_pattern)
    
    if not files:
        return jsonify({"summary": "최근 수집된 뉴스 데이터가 없어 이유를 분석할 수 없습니다."}), 404
    
    # 가장 최근에 수정된 파일 선택
    latest_file = max(files, key=os.path.getctime)
    
    try:
        with open(latest_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        details = data.get("details", [])
        # '이유 없음'을 제외한 실제 이유들만 수집
        reasons = [item.get("reason") for item in details if item.get("reason") and item.get("reason") != "이유 없음"]
        
        if not reasons:
            return jsonify({"summary": "최근 뉴스는 있으나, 뚜렷한 상승/하락 이유를 감지하지 못했습니다."})
        
        # 2. 토큰 절약 및 빠른 요약을 위해 최신 15개 이유 정도만 추림
        reasons_text = "\n- ".join(reasons[:15])
        
        # 3. Ollama 프롬프트 구성
        prompt = (
            f"다음은 종목코드 {code}에 대한 최근 뉴스의 주요 내용들입니다:\n- {reasons_text}\n\n"
            "이 내용들을 종합하여, 3줄 이내로 명확하고 간결하게 요약해 주세요. 친절한 전문가의 말투로 작성해 주세요."
        )
        
        # 4. Ollama를 통해 요약본 생성 (모델명 'llama3'는 현재 사용 중인 모델 이름으로 맞춰주세요)
        response = ollama.chat(model='Gemma4:E4B', messages=[
            {"role": "system", "content": "당신은 핵심만 짚어주는 날카로운 금융 분석가입니다."},
            {"role": "user", "content": prompt}
        ])
        
        summary_text = response['message']['content']
        return jsonify({"summary": summary_text})
        
    except Exception as e:
        print(f"이유 요약 중 에러 발생: {e}")
        return jsonify({"summary": "예측 이유를 생성하는 중 서버에서 오류가 발생했습니다."}), 500
    
if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
