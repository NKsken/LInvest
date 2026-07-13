function renderPredictionUI(stockCode, diff, isUp) {
    const statusContainer = document.getElementById('predict-status');
    const gaugeBar = document.getElementById('gauge-bar');
    
    // [수정된 부분] 계산의 기준이 되는 가격을 전일 종가로 설정합니다.
    const basePrice = typeof PAST_PRICE !== 'undefined' ? PAST_PRICE : 0;
    
    // 변동 금액 계산: 전일 종가 * (예측퍼센트 / 100)
    const wonDiff = Math.abs(Math.round(basePrice * (diff / 100)));
    const wonDiffFormatted = wonDiff.toLocaleString(); // 세자리 콤마 추가
    
    if (!statusContainer || !gaugeBar) return;

    // 1. 게이지 수치 계산 및 최소 너비 보정
    const limitedDiff = Math.max(-30, Math.min(30, diff));
    let widthPercentage = (Math.abs(limitedDiff) / 30) * 50;
    if (widthPercentage > 0 && widthPercentage < 2) widthPercentage = 2;
    
    const leftPos = isUp ? '50%' : (50 - widthPercentage) + '%';
    const targetColor = isUp ? '#f44336' : '#2196f3'; 
    const actionText = isUp ? '오를' : '내릴'; // 상승/하락 문구 선택

    // 2. 애니메이션 초기화 및 실행
    gaugeBar.style.transition = 'none';
    gaugeBar.style.width = '0%';
    gaugeBar.style.left = '50%';
    gaugeBar.style.backgroundColor = '#adb5bd';
    
    setTimeout(() => {
        gaugeBar.style.transition = 'all 0.8s cubic-bezier(0.2, 0.8, 0.2, 1)';
        gaugeBar.style.width = widthPercentage + '%';
        gaugeBar.style.left = leftPos;
        gaugeBar.style.backgroundColor = targetColor;
    }, 50);

    // 3. 결과 텍스트 업데이트
    statusContainer.innerHTML = `
        <div style="animation: fadeIn 0.5s ease-out;">
            <p class="predicted-value-enabled">
                어제 종가보다 <span style="font-weight:bold; color:${targetColor}">${isUp ? '+' : ''}${diff.toFixed(2)}%</span>로 예측되어<br>
                <span style="font-weight:bold; color:${targetColor}">${wonDiffFormatted}원</span> ${actionText}것 같아요
            </p>
        </div>
    `;

    const reasonBtn = document.getElementById("predictReasonBtn");
    if (reasonBtn) {
        reasonBtn.style.display = "inline-block"; // 숨겨둔 버튼을 화면에 표시
    }
}

async function runPrediction(stockCode) {
    const statusContainer = document.getElementById('predict-status');
    const gaugeBar = document.getElementById('gauge-bar');
    const reasonBtn = document.getElementsByClassName('reasonBtn')[0];
    
    if (!statusContainer || !gaugeBar) return;

    // 초기 상태: 로딩 표시
    statusContainer.innerHTML = `<p style="padding-top:25px;">분석 중...</p><div class="loader"></div>`;
    gaugeBar.style.width = '0%';
    gaugeBar.style.left = '50%';
    gaugeBar.className = 'gauge-bar';

    try {
        const response = await fetch('/predict', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ code: stockCode })
        });

        if (!response.ok) throw new Error("서버 응답 오류");

        const data = await response.json();

        if (data.status === "success") {
            const diff = parseFloat(data.diff);
            const isUp = diff >= 0;

            // 세션 저장소에 저장 (새로고침 유지용)
            const predData = { diff, isUp, timestamp: new Date().getTime() };
            sessionStorage.setItem(`pred_${stockCode}`, JSON.stringify(predData));

            // UI 그리기 호출
            renderPredictionUI(stockCode, diff, isUp);
        } else {
            // 서버에서 실패 응답을 보낸 경우 (데이터 부족 등)
            statusContainer.innerHTML = `
                <p class="empty-msg" style="padding-top: 50px; color: #888;">${data.text || '데이터가 부족하여 예측할 수 없습니다.'}</p>
                <button onclick="runPrediction('${stockCode}')" class="tab-btn active" style="margin-top: 15px;">재시도</button>
            `;
        }
    } catch (error) {
        console.error("Prediction error:", error);
        statusContainer.innerHTML = `
            <p class="predicted-value-disabled">분석에 실패했습니다</p>
            <p class="empty-msg" style="font-size: 12px;">원인: ${error.message}</p>
            <button onclick="runPrediction('${stockCode}')" class="tab-btn active" style="margin-top: 15px;">재시도</button>
        `;
    }
}

document.addEventListener("DOMContentLoaded", () => {
    const reasonBtn = document.getElementById("predictReasonBtn");
    const reasonModal = document.getElementById("reasonModal");
    const closeBtn = document.querySelector(".close-btn");
    const reasonText = document.getElementById("reasonText");

    // 예측 버튼을 누르고 예측이 끝났다고 가정할 때 버튼을 보이게 하는 예시
    // (실제 예측 성공 로직(fetch then) 내부에 넣어주세요)
    // reasonBtn.style.display = "inline-block"; 

    // 버튼 클릭 시 팝업 열기 및 API 호출
    reasonBtn.addEventListener("click", async () => {
        reasonModal.style.display = "block";
        reasonText.innerHTML = "최근 뉴스 데이터를 분석하여 이유를 요약 중입니다... <br>(이 작업은 수 초 정도 걸릴 수 있습니다.)";

        try {
            // STOCK_CODE는 stock.html에 정의된 전역 변수를 사용
            const response = await fetch(`/api/predict_reason/${STOCK_CODE}`);
            if (!response.ok) throw new Error("서버 응답 오류");
            
            const data = await response.json();
	    reasonText.innerHTML = data.summary.replace(/\*\*/g, '').replace(/\n/g, '<br>');
        } catch (error) {
            reasonText.innerHTML = "예측 이유를 불러오는 데 실패했습니다. ";
            console.error(error);
        }
    });

    // 닫기 버튼(X) 클릭 시 모달 닫기
    closeBtn.addEventListener("click", () => {
        reasonModal.style.display = "none";
    });

    // 모달 바깥의 어두운 배경 클릭 시 닫기
    window.addEventListener("click", (event) => {
        if (event.target === reasonModal) {
            reasonModal.style.display = "none";
        }
    });
});
