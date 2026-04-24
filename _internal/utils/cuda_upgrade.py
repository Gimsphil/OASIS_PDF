# utils/cuda_upgrade.py — CUDA torch 업그레이드 헬퍼
"""
배포판은 CPU-only torch 로 배포한다.
앱 첫 실행 시 NVIDIA GPU 가 감지되면 사용자에게 CUDA 버전 업그레이드를 안내한다.
"""
from __future__ import annotations
import subprocess
import sys
import logging

logger = logging.getLogger(__name__)

# PyTorch CUDA 12.1 wheel index
_CUDA_INDEX = 'https://download.pytorch.org/whl/cu121'
# CPU-only 여부 판별: torch 버전 문자열에 '+cpu' 가 포함되면 CPU 전용
_CPU_TAG = '+cpu'


def is_cpu_only_torch() -> bool:
    """현재 설치된 torch 가 CPU-only 버전인지 확인."""
    try:
        import torch
        return _CPU_TAG in torch.__version__
    except Exception:
        return False


def has_nvidia_gpu() -> bool:
    """NVIDIA GPU 가 시스템에 존재하는지 확인 (nvidia-smi 사용)."""
    try:
        result = subprocess.run(
            ['nvidia-smi', '--query-gpu=name', '--format=csv,noheader'],
            capture_output=True, text=True, timeout=5,
            creationflags=0x08000000 if sys.platform == 'win32' else 0,
        )
        return result.returncode == 0 and result.stdout.strip() != ''
    except Exception:
        return False


def get_gpu_name() -> str:
    """GPU 이름 반환. 감지 실패 시 빈 문자열."""
    try:
        result = subprocess.run(
            ['nvidia-smi', '--query-gpu=name', '--format=csv,noheader'],
            capture_output=True, text=True, timeout=5,
            creationflags=0x08000000 if sys.platform == 'win32' else 0,
        )
        if result.returncode == 0:
            return result.stdout.strip().split('\n')[0]
    except Exception:
        pass
    return ''


def should_offer_upgrade() -> tuple[bool, str]:
    """
    CUDA 업그레이드 안내를 표시해야 하는지 반환.
    (표시 여부, GPU 이름)
    """
    if not is_cpu_only_torch():
        return False, ''   # 이미 CUDA 버전
    if not has_nvidia_gpu():
        return False, ''   # GPU 없음
    return True, get_gpu_name()


def install_cuda_torch(progress_callback=None) -> tuple[bool, str]:
    """
    CUDA torch 를 pip 으로 설치한다.
    progress_callback(str): 진행 상황 텍스트를 전달하는 콜백 (선택)
    반환: (성공 여부, 오류 메시지)
    """
    try:
        cmd = [
            sys.executable, '-m', 'pip', 'install',
            'torch', 'torchvision', 'torchaudio',
            '--index-url', _CUDA_INDEX,
            '--upgrade',
        ]
        if progress_callback:
            progress_callback('CUDA torch 다운로드 중… (수 분 소요될 수 있습니다)')

        logger.info('CUDA torch 설치 시작: %s', ' '.join(cmd))
        result = subprocess.run(
            cmd,
            capture_output=True, text=True,
            creationflags=0x08000000 if sys.platform == 'win32' else 0,
        )
        if result.returncode == 0:
            logger.info('CUDA torch 설치 완료')
            return True, ''
        else:
            err = result.stderr[-500:] if result.stderr else '알 수 없는 오류'
            logger.error('CUDA torch 설치 실패: %s', err)
            return False, err
    except Exception as e:
        return False, str(e)
