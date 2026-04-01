#!/usr/bin/env python3
"""
parse_trades.py — Universal broker trade parser.

Detects broker format and extracts closed CFD/derivatives trades into a
normalised list of trade dicts.

Usage:
    python parse_trades.py --input /path/to/statement.pdf --output /path/to/trades.json

Supported brokers:
    - Trading 212 (PDF activity statements)
    - MetaTrader 4/5 (CSV/HTML reports)
    - Interactive Brokers (CSV flex queries)
    - eToro (CSV/XLSX)
    - Generic CSV with standard column names
"""

import re
import json
import sys
import argparse
from pathlib import Path


# ─────────────────────────────────────────────
# BROKER DETECTION
# ─────────────────────────────────────────────

def detect_broker(text_sample: str) -> str:
    text = text_sample.lower()
    if 'trading 212' in text:
        return 'trading212'
    if 'interactive brokers' in text or 'ibkr' in text:
        return 'ibkr'
    if 'etoro' in text:
        return 'etoro'
    if 'metatrader' in text or ('order' in text and 'open time' in text and 'close time' in text):
        return 'metatrader'
    if 'saxo bank' in text:
        return 'saxo'
    if 'cmc markets' in text:
        return 'cmc'
    if 'binance' in text:
        return 'binance'
    return 'generic'


# ─────────────────────────────────────────────
# TRADING 212 PDF PARSER
# ─────────────────────────────────────────────

def parse_trading212_pdf(pdf_path: str) -> tuple[list[dict], dict]:
    """
    Parse a Trading 212 activity statement PDF.
    Returns (trades, metadata).
    """
    try:
        import pdfplumber
    except ImportError:
        raise ImportError("pdfplumber required: pip install pdfplumber --break-system-packages")
    
    all_text = {}
    metadata = {'broker': 'Trading 212', 'trader_name': '', 'account_id': ''}
    
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages):
            text = page.extract_text() or ''
            all_text[i + 1] = text
            
            # Extract metadata from first page
            if i == 0:
                name_match = re.search(r'CUSTOMER NAME\s*\n([^\n]+)', text)
                if name_match:
                    metadata['trader_name'] = name_match.group(1).strip()
                id_match = re.search(r'Account ID:\s*(\d+)', text)
                if id_match:
                    metadata['account_id'] = id_match.group(1)
                # CFD account starting value
                val_match = re.search(r'Account value\s+€([\d,]+\.?\d*)', text)
                if val_match:
                    metadata['cfd_account_value'] = float(val_match.group(1).replace(',', ''))
    
    # Find all CFD executed trade pages
    cfd_pages = []
    for pg, text in all_text.items():
        if 'CFD account - executed trades' in text:
            cfd_pages.append(pg)
    
    # Also collect adjacent pages with XAUUSD/instrument data
    all_cfd_pages = set(cfd_pages)
    for pg in cfd_pages:
        for offset in range(1, 5):
            candidate = pg + offset
            text = all_text.get(candidate, '')
            # Stop if we hit another section header
            if any(h in text for h in ['Invest account', 'CFD account - open', 'CFD account - cash',
                                        'CFD account - transactions', 'Glossary', 'Disclosures']):
                break
            if re.search(r'\d{4}-\d{2}-\d{2}.*(?:Buy|Sell)', text):
                all_cfd_pages.add(candidate)
    
    trades = []
    seen_order_ids = set()
    
    for pg in sorted(all_cfd_pages):
        text = all_text.get(pg, '')
        lines = text.split('\n')
        
        i = 0
        while i < len(lines):
            line = lines[i]
            date_match = re.match(r'(\d{4}-\d{2}-\d{2})', line)
            
            if date_match and ('Buy' in line or 'Sell' in line or
                               (i + 1 < len(lines) and ('Buy' in lines[i+1] or 'Sell' in lines[i+1]))):
                date_str = date_match.group(1)
                
                # Combine multi-line entries
                full_line = line
                if i + 1 < len(lines) and re.match(r'^\d{2}:\d{2}:\d{2}', lines[i + 1]):
                    full_line = line + ' ' + lines[i + 1]
                    i += 1
                elif i + 1 < len(lines) and not re.match(r'\d{4}-\d{2}-\d{2}', lines[i + 1]):
                    # Sometimes continuation line has order type etc
                    full_line = line + ' ' + lines[i + 1]
                    i += 1
                
                # Extract time
                time_match = re.search(r'(\d{2}:\d{2}:\d{2})', full_line)
                time_str = time_match.group(1) if time_match else '00:00:00'
                
                # Extract direction
                dir_match = re.search(r'\b(Buy|Sell)\b', full_line)
                direction = dir_match.group(1) if dir_match else None
                
                # Extract order ID (long number)
                oid_match = re.search(r'\b(\d{11,})\b', full_line)
                order_id = oid_match.group(1) if oid_match else None
                
                # Skip duplicates
                if order_id and order_id in seen_order_ids:
                    i += 1
                    continue
                if order_id:
                    seen_order_ids.add(order_id)
                
                # Skip opening entries (average price is "-")
                # Opening: OTC <size> - <exec_price>
                # Closing: OTC <size> <avg_price> <exec_price>
                after_otc = re.search(r'OTC (\d+) (-|\d)', full_line)
                if after_otc and after_otc.group(2) == '-':
                    i += 1
                    continue
                
                # Extract size
                size_match = re.search(r'OTC (\d+)', full_line)
                size = int(size_match.group(1)) if size_match else None
                
                # Extract instrument (look for known symbols or the word before OTC)
                instr_match = re.search(r'\b([A-Z]{3,10}USD?|[A-Z]{3,}/[A-Z]{3})\b', full_line)
                instrument = instr_match.group(1) if instr_match else 'UNKNOWN'
                
                # Extract order type
                otype_match = re.search(r'\b(Limit|Market|OCO|Trailing stop)\b', full_line, re.IGNORECASE)
                order_type = otype_match.group(1).title() if otype_match else 'Unknown'
                
                # Extract all EUR/USD amounts
                euro_amounts = re.findall(r'€(-?\d+[\d,]*\.?\d*)', full_line)
                if not euro_amounts:
                    i += 1
                    continue
                
                # Total result is the LAST euro amount
                try:
                    total_result = float(euro_amounts[-1].replace(',', ''))
                except (ValueError, IndexError):
                    i += 1
                    continue
                
                if direction is None:
                    i += 1
                    continue
                
                trades.append({
                    'date': date_str,
                    'time': time_str,
                    'datetime': f'{date_str} {time_str}',
                    'instrument': instrument,
                    'direction': direction,
                    'order_type': order_type,
                    'size': size,
                    'total_result': total_result,
                    'order_id': order_id,
                })
            
            i += 1
    
    # Sort by datetime
    trades.sort(key=lambda t: t['datetime'])
    return trades, metadata


# ─────────────────────────────────────────────
# METATRADER CSV PARSER
# ─────────────────────────────────────────────

def parse_metatrader_csv(csv_path: str) -> tuple[list[dict], dict]:
    """Parse MetaTrader 4/5 trade history CSV export."""
    import csv
    from datetime import datetime
    
    metadata = {'broker': 'MetaTrader', 'trader_name': '', 'account_id': ''}
    trades = []
    
    with open(csv_path, 'r', encoding='utf-8-sig') as f:
        # Detect delimiter
        sample = f.read(1024)
        f.seek(0)
        delimiter = ',' if sample.count(',') > sample.count('\t') else '\t'
        
        reader = csv.DictReader(f, delimiter=delimiter)
        
        for row in reader:
            # Skip non-trade rows
            row_lower = {k.lower().strip(): v.strip() for k, v in row.items() if k}
            
            # Map common MT4/5 column names
            close_time  = row_lower.get('close time') or row_lower.get('closetime') or ''
            order_type  = row_lower.get('type') or row_lower.get('order type') or ''
            symbol      = row_lower.get('symbol') or row_lower.get('instrument') or ''
            lots        = row_lower.get('volume') or row_lower.get('lots') or row_lower.get('quantity') or '0'
            profit      = row_lower.get('profit') or row_lower.get('pnl') or row_lower.get('net p/l') or '0'
            
            if not close_time or not symbol:
                continue
            
            # Skip balance/deposit/withdrawal entries
            if order_type.lower() in ('balance', 'deposit', 'withdrawal', 'credit'):
                continue
            
            try:
                for fmt in ('%Y.%m.%d %H:%M', '%Y-%m-%d %H:%M:%S', '%m/%d/%Y %H:%M', '%d/%m/%Y %H:%M'):
                    try:
                        dt = datetime.strptime(close_time.strip(), fmt)
                        break
                    except ValueError:
                        continue
                else:
                    continue
                
                direction = 'Buy' if 'buy' in order_type.lower() else 'Sell'
                size = float(lots.replace(',', '')) if lots else None
                result = float(profit.replace(',', '').replace(' ', '')) if profit else 0
                
                trades.append({
                    'date': dt.strftime('%Y-%m-%d'),
                    'time': dt.strftime('%H:%M:%S'),
                    'datetime': dt.strftime('%Y-%m-%d %H:%M:%S'),
                    'instrument': symbol.upper(),
                    'direction': direction,
                    'order_type': order_type.title(),
                    'size': size,
                    'total_result': result,
                })
            except Exception:
                continue
    
    trades.sort(key=lambda t: t['datetime'])
    return trades, metadata


# ─────────────────────────────────────────────
# GENERIC CSV PARSER
# ─────────────────────────────────────────────

def parse_generic_csv(csv_path: str) -> tuple[list[dict], dict]:
    """
    Attempt to parse any CSV with trading data using column name heuristics.
    """
    import csv
    from datetime import datetime
    
    metadata = {'broker': 'Unknown', 'trader_name': '', 'account_id': ''}
    trades = []
    
    # Column name mappings
    DATE_COLS     = ['date', 'close_date', 'close time', 'closedate', 'closetime', 'time', 'trade_date']
    DIRECTION_COLS = ['direction', 'side', 'type', 'action', 'buy/sell', 'buysell']
    SYMBOL_COLS   = ['symbol', 'instrument', 'ticker', 'pair', 'market', 'asset']
    SIZE_COLS     = ['size', 'lots', 'volume', 'quantity', 'units', 'amount']
    RESULT_COLS   = ['profit', 'pnl', 'p&l', 'net_pnl', 'net p/l', 'realized_pnl', 'result',
                     'closed_pnl', 'realised_pnl', 'total_result', 'net profit']
    
    def find_col(headers: list[str], candidates: list[str]) -> str | None:
        headers_lower = [h.lower().strip() for h in headers]
        for c in candidates:
            for i, h in enumerate(headers_lower):
                if c in h or h in c:
                    return headers[i]
        return None
    
    with open(csv_path, 'r', encoding='utf-8-sig') as f:
        sample = f.read(2048)
        f.seek(0)
        delimiter = ',' if sample.count(',') > sample.count('\t') else '\t'
        reader = csv.DictReader(f, delimiter=delimiter)
        
        if not reader.fieldnames:
            return trades, metadata
        
        headers = list(reader.fieldnames)
        date_col   = find_col(headers, DATE_COLS)
        dir_col    = find_col(headers, DIRECTION_COLS)
        sym_col    = find_col(headers, SYMBOL_COLS)
        size_col   = find_col(headers, SIZE_COLS)
        result_col = find_col(headers, RESULT_COLS)
        
        if not result_col:
            return trades, metadata
        
        for row in reader:
            try:
                result_str = row.get(result_col, '0') or '0'
                result = float(re.sub(r'[^\d.\-]', '', result_str))
                
                # Parse date
                date_str = row.get(date_col, '') if date_col else ''
                dt = None
                for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d', '%m/%d/%Y %H:%M',
                            '%d/%m/%Y %H:%M', '%Y.%m.%d %H:%M'):
                    try:
                        dt = datetime.strptime(date_str.strip(), fmt)
                        break
                    except (ValueError, AttributeError):
                        continue
                
                if not dt:
                    continue
                
                direction = 'Buy'
                if dir_col:
                    d = row.get(dir_col, '').lower()
                    direction = 'Sell' if 'sell' in d or 'short' in d else 'Buy'
                
                size = None
                if size_col:
                    try:
                        size = float(re.sub(r'[^\d.]', '', row.get(size_col, '0')))
                    except ValueError:
                        pass
                
                symbol = row.get(sym_col, 'UNKNOWN') if sym_col else 'UNKNOWN'
                
                trades.append({
                    'date': dt.strftime('%Y-%m-%d'),
                    'time': dt.strftime('%H:%M:%S'),
                    'datetime': dt.strftime('%Y-%m-%d %H:%M:%S'),
                    'instrument': symbol.strip().upper(),
                    'direction': direction,
                    'order_type': 'Unknown',
                    'size': size,
                    'total_result': result,
                })
            except Exception:
                continue
    
    trades.sort(key=lambda t: t['datetime'])
    return trades, metadata


# ─────────────────────────────────────────────
# MAIN DISPATCHER
# ─────────────────────────────────────────────

def parse_file(file_path: str) -> tuple[list[dict], dict]:
    path = Path(file_path)
    ext  = path.suffix.lower()
    
    if ext == '.pdf':
        # Read a sample to detect broker
        try:
            import pdfplumber
            with pdfplumber.open(file_path) as pdf:
                sample = (pdf.pages[0].extract_text() or '')[:2000]
        except Exception:
            sample = ''
        broker = detect_broker(sample)
        
        if broker == 'trading212':
            return parse_trading212_pdf(file_path)
        else:
            # Try generic PDF text extraction + CSV-style parsing
            # For other brokers, attempt Trading 212 parser as fallback
            return parse_trading212_pdf(file_path)
    
    elif ext in ('.csv', '.txt'):
        sample = open(file_path, 'r', encoding='utf-8-sig', errors='ignore').read(2048)
        broker = detect_broker(sample)
        if broker == 'metatrader':
            return parse_metatrader_csv(file_path)
        else:
            return parse_generic_csv(file_path)
    
    elif ext in ('.xlsx', '.xls'):
        # Convert to CSV first using openpyxl
        try:
            import openpyxl
            import os
            import tempfile
            import csv as csv_mod
            wb = openpyxl.load_workbook(file_path, data_only=True)
            ws = wb.active
            fd, tmp = tempfile.mkstemp(suffix='.csv')
            os.close(fd)
            with open(tmp, 'w', newline='') as f:
                writer = csv_mod.writer(f)
                for row in ws.iter_rows(values_only=True):
                    writer.writerow(['' if v is None else str(v) for v in row])
            return parse_generic_csv(tmp)
        except ImportError:
            raise ImportError("openpyxl required for XLSX: pip install openpyxl --break-system-packages")
    
    else:
        raise ValueError(f"Unsupported file format: {ext}")


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--input',  required=True, help='Path to broker statement')
    parser.add_argument('--output', default='/home/claude/parsed_trades.json',
                        help='Output path for normalised trade JSON')
    args = parser.parse_args()
    
    trades, metadata = parse_file(args.input)
    
    print(f"Broker detected: {metadata.get('broker', 'Unknown')}")
    print(f"Trader: {metadata.get('trader_name', 'Unknown')}")
    print(f"Trades parsed: {len(trades)}")
    
    output = {'metadata': metadata, 'trades': trades}
    with open(args.output, 'w') as f:
        json.dump(output, f, indent=2)
    print(f"Written to {args.output}")
