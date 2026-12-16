# SPDX-License-Identifier: GPL-3.0-or-later
"""Advertise installed decoder availability and actual enabled service features."""
import re, subprocess

def probe(args):
    try:
        return subprocess.check_output(args,stderr=subprocess.STDOUT,text=True,timeout=8)
    except (OSError,subprocess.SubprocessError): return ''

def capabilities(delivery=False):
    decoders=set(re.findall(r'^\s*V[.A-Z]{5}\s+(\w+)\s',probe(['ffmpeg','-hide_banner','-decoders']),re.M))
    heif=probe(['heif-convert','--list-decoders'])
    return dict(version='0.0.8',packageMinVersion='1.7.0-0775',featureImageConversion=True,
                supportHevc='hevc' in decoders and bool(re.search(r'libde265|HEVC|H\.265',heif,re.I)),
                supportVc1='vc1' in decoders,supportVp9='vp9' in decoders,supportMpeg2='mpeg2video' in decoders,
                featureVideoTranscoding=delivery,featureDownload=delivery,suggestedBatchSize=2)
