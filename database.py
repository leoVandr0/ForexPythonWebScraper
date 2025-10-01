import sqlite3
import json
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Tuple
import logging

logger = logging.getLogger(__name__)

class TradingDatabase:
    def __init__(self, db_path: str = "trading_data.db"):
        self.db_path = db_path
        self.init_database()
    
    def init_database(self):
        """Initialize database tables"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            
            # Price Data Table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS price_data (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    instrument TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    timestamp DATETIME NOT NULL,
                    open_price REAL,
                    high_price REAL,
                    low_price REAL,
                    close_price REAL,
                    volume INTEGER,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(instrument, timeframe, timestamp)
                )
            """)
            
            # Bias Signals Table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS bias_signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    instrument TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    signal_date DATETIME NOT NULL,
                    bias TEXT NOT NULL,
                    confidence TEXT NOT NULL,
                    score REAL NOT NULL,
                    max_score REAL NOT NULL,
                    reasons TEXT,
                    summary TEXT,
                    recommendation TEXT,
                    data_quality TEXT,
                    entry_price REAL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            # Trade Ledger Table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS trade_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    signal_id INTEGER NOT NULL,
                    instrument TEXT NOT NULL,
                    trade_type TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    entry_date DATETIME NOT NULL,
                    exit_price REAL,
                    exit_date DATETIME,
                    target_price REAL,
                    stop_loss_price REAL,
                    holding_period_hours INTEGER,
                    pnl_percent REAL,
                    pnl_points REAL,
                    is_correct BOOLEAN,
                    trade_status TEXT DEFAULT 'open',
                    reward_risk_ratio REAL,
                    max_favorable_move REAL,
                    max_adverse_move REAL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (signal_id) REFERENCES bias_signals (id)
                )
            """)
            
            # Performance Metrics Table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS performance_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    instrument TEXT NOT NULL,
                    period_start DATETIME NOT NULL,
                    period_end DATETIME NOT NULL,
                    total_signals INTEGER NOT NULL,
                    total_trades INTEGER NOT NULL,
                    correct_trades INTEGER NOT NULL,
                    win_rate REAL NOT NULL,
                    avg_pnl_percent REAL NOT NULL,
                    total_pnl_percent REAL NOT NULL,
                    avg_holding_period REAL NOT NULL,
                    max_drawdown REAL NOT NULL,
                    sharpe_ratio REAL,
                    profit_factor REAL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            # Create indexes for better performance
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_price_instrument_time ON price_data(instrument, timeframe, timestamp)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_signals_instrument_date ON bias_signals(instrument, signal_date)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_trades_signal_id ON trade_ledger(signal_id)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_performance_instrument ON performance_metrics(instrument, period_start)")
            
            conn.commit()
            logger.info("Database initialized successfully")
    
    def store_price_data(self, instrument: str, timeframe: str, timestamp: datetime, 
                        open_price: float, high_price: float, low_price: float, 
                        close_price: float, volume: int = None):
        """Store price data for an instrument"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT OR REPLACE INTO price_data 
                    (instrument, timeframe, timestamp, open_price, high_price, low_price, close_price, volume)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (instrument, timeframe, timestamp, open_price, high_price, low_price, close_price, volume))
                conn.commit()
        except Exception as e:
            logger.error(f"Error storing price data: {e}")
    
    def store_bias_signal(self, instrument: str, timeframe: str, signal_date: datetime,
                         bias: str, confidence: str, score: float, max_score: float,
                         reasons: List[str], summary: str, recommendation: Dict,
                         data_quality: str, entry_price: float = None) -> int:
        """Store a bias signal and return the signal ID"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO bias_signals 
                    (instrument, timeframe, signal_date, bias, confidence, score, max_score, 
                     reasons, summary, recommendation, data_quality, entry_price)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (instrument, timeframe, signal_date, bias, confidence, score, max_score,
                      json.dumps(reasons), summary, json.dumps(recommendation), data_quality, entry_price))
                
                signal_id = cursor.lastrowid
                conn.commit()
                return signal_id
        except Exception as e:
            logger.error(f"Error storing bias signal: {e}")
            return None
    
    def create_trade(self, signal_id: int, instrument: str, trade_type: str, 
                    entry_price: float, entry_date: datetime, target_price: float = None,
                    stop_loss_price: float = None, reward_risk_ratio: float = 2.0) -> int:
        """Create a new trade entry with proper trade parameters"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO trade_ledger 
                    (signal_id, instrument, trade_type, entry_price, entry_date, 
                     target_price, stop_loss_price, reward_risk_ratio, trade_status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open')
                """, (signal_id, instrument, trade_type, entry_price, entry_date,
                      target_price, stop_loss_price, reward_risk_ratio))
                
                trade_id = cursor.lastrowid
                conn.commit()
                return trade_id
        except Exception as e:
            logger.error(f"Error creating trade: {e}")
            return None
    
    def close_trade(self, trade_id: int, exit_price: float, exit_date: datetime):
        """Close a trade and calculate P&L"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                # Get trade details
                cursor.execute("""
                    SELECT entry_price, signal_id FROM trade_ledger WHERE id = ?
                """, (trade_id,))
                trade = cursor.fetchone()
                
                if not trade:
                    logger.error(f"Trade {trade_id} not found")
                    return
                
                entry_price, signal_id = trade
                
                # Calculate P&L
                pnl_percent = ((exit_price - entry_price) / entry_price) * 100
                
                # Get signal bias to determine if trade was correct
                cursor.execute("""
                    SELECT bias FROM bias_signals WHERE id = ?
                """, (signal_id,))
                signal = cursor.fetchone()
                
                if signal:
                    bias = signal[0]
                    is_correct = self._determine_trade_correctness(bias, pnl_percent)
                else:
                    is_correct = None
                
                # Update trade
                cursor.execute("""
                    UPDATE trade_ledger 
                    SET exit_price = ?, exit_date = ?, pnl_percent = ?, 
                        is_correct = ?, trade_status = 'closed'
                    WHERE id = ?
                """, (exit_price, exit_date, pnl_percent, is_correct, trade_id))
                
                conn.commit()
                logger.info(f"Trade {trade_id} closed: P&L {pnl_percent:.2f}%")
                
        except Exception as e:
            logger.error(f"Error closing trade: {e}")
    
    def simulate_trade_outcome(self, trade_id: int, price_data: List[Dict]) -> Dict:
        """Simulate trade outcome using historical price data"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                # Get trade details
                cursor.execute("""
                    SELECT t.*, s.bias, s.confidence 
                    FROM trade_ledger t
                    JOIN bias_signals s ON t.signal_id = s.id
                    WHERE t.id = ?
                """, (trade_id,))
                
                trade = cursor.fetchone()
                if not trade:
                    return {'error': 'Trade not found'}
                
                trade_dict = dict(zip([desc[0] for desc in cursor.description], trade))
                
                # Find price data after entry date
                entry_date = datetime.fromisoformat(trade_dict['entry_date'])
                relevant_prices = [
                    p for p in price_data 
                    if datetime.fromisoformat(p['timestamp']) > entry_date
                ]
                
                if not relevant_prices:
                    return {'error': 'No price data available'}
                
                # Simulate trade outcome
                entry_price = trade_dict['entry_price']
                trade_type = trade_dict['trade_type']
                target_price = trade_dict['target_price']
                stop_loss_price = trade_dict['stop_loss_price']
                
                max_favorable = 0
                max_adverse = 0
                exit_price = None
                exit_date = None
                holding_period_hours = 0
                
                for price_point in relevant_prices:
                    current_price = price_point['close']
                    high_price = price_point['high']
                    low_price = price_point['low']
                    price_time = datetime.fromisoformat(price_point['timestamp'])
                    
                    # Calculate holding period
                    holding_period_hours = (price_time - entry_date).total_seconds() / 3600
                    
                    if trade_type == 'LONG':
                        # Long trade simulation
                        favorable_move = (high_price - entry_price) / entry_price * 100
                        adverse_move = (low_price - entry_price) / entry_price * 100
                        
                        max_favorable = max(max_favorable, favorable_move)
                        max_adverse = min(max_adverse, adverse_move)
                        
                        # Check for target hit
                        if target_price and high_price >= target_price:
                            exit_price = target_price
                            exit_date = price_time
                            break
                        
                        # Check for stop loss hit
                        if stop_loss_price and low_price <= stop_loss_price:
                            exit_price = stop_loss_price
                            exit_date = price_time
                            break
                            
                    else:  # SHORT trade
                        # Short trade simulation
                        favorable_move = (entry_price - low_price) / entry_price * 100
                        adverse_move = (entry_price - high_price) / entry_price * 100
                        
                        max_favorable = max(max_favorable, favorable_move)
                        max_adverse = min(max_adverse, adverse_move)
                        
                        # Check for target hit
                        if target_price and low_price <= target_price:
                            exit_price = target_price
                            exit_date = price_time
                            break
                        
                        # Check for stop loss hit
                        if stop_loss_price and high_price >= stop_loss_price:
                            exit_price = stop_loss_price
                            exit_date = price_time
                            break
                
                # If no exit triggered, use last price
                if not exit_price:
                    exit_price = relevant_prices[-1]['close']
                    exit_date = datetime.fromisoformat(relevant_prices[-1]['timestamp'])
                
                # Calculate P&L
                if trade_type == 'LONG':
                    pnl_percent = (exit_price - entry_price) / entry_price * 100
                    pnl_points = exit_price - entry_price
                else:  # SHORT
                    pnl_percent = (entry_price - exit_price) / entry_price * 100
                    pnl_points = entry_price - exit_price
                
                # Determine if trade was correct
                is_correct = pnl_percent > 0
                
                # Update trade record
                cursor.execute("""
                    UPDATE trade_ledger 
                    SET exit_price = ?, exit_date = ?, pnl_percent = ?, pnl_points = ?,
                        is_correct = ?, trade_status = 'closed', holding_period_hours = ?,
                        max_favorable_move = ?, max_adverse_move = ?
                    WHERE id = ?
                """, (exit_price, exit_date, pnl_percent, pnl_points, is_correct,
                      holding_period_hours, max_favorable, max_adverse, trade_id))
                
                conn.commit()
                
                return {
                    'trade_id': trade_id,
                    'exit_price': exit_price,
                    'exit_date': exit_date,
                    'pnl_percent': pnl_percent,
                    'pnl_points': pnl_points,
                    'is_correct': is_correct,
                    'holding_period_hours': holding_period_hours,
                    'max_favorable_move': max_favorable,
                    'max_adverse_move': max_adverse
                }
                
        except Exception as e:
            logger.error(f"Error simulating trade outcome: {e}")
            return {'error': str(e)}
    
    def calculate_performance_metrics(self, instrument: str, period_days: int = 30) -> Dict:
        """Calculate comprehensive performance metrics"""
        try:
            start_date = datetime.now() - timedelta(days=period_days)
            
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                # Get trade statistics
                cursor.execute("""
                    SELECT 
                        COUNT(*) as total_trades,
                        SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END) as correct_trades,
                        AVG(pnl_percent) as avg_pnl_percent,
                        SUM(pnl_percent) as total_pnl_percent,
                        AVG(holding_period_hours) as avg_holding_period,
                        MAX(pnl_percent) as max_win,
                        MIN(pnl_percent) as max_loss,
                        AVG(max_favorable_move) as avg_max_favorable,
                        AVG(max_adverse_move) as avg_max_adverse
                    FROM trade_ledger 
                    WHERE instrument = ? AND trade_status = 'closed' 
                    AND entry_date >= ?
                """, (instrument, start_date))
                
                stats = cursor.fetchone()
                
                if not stats or stats[0] == 0:
                    return {'error': 'No trades found for analysis'}
                
                total_trades, correct_trades, avg_pnl, total_pnl, avg_holding, max_win, max_loss, avg_favorable, avg_adverse = stats
                
                # Calculate metrics
                win_rate = (correct_trades / total_trades) * 100
                
                # Calculate drawdown (simplified)
                cursor.execute("""
                    SELECT pnl_percent FROM trade_ledger 
                    WHERE instrument = ? AND trade_status = 'closed' 
                    AND entry_date >= ?
                    ORDER BY entry_date
                """, (instrument, start_date))
                
                pnl_history = [row[0] for row in cursor.fetchall()]
                cumulative_pnl = 0
                peak = 0
                max_drawdown = 0
                
                for pnl in pnl_history:
                    cumulative_pnl += pnl
                    peak = max(peak, cumulative_pnl)
                    drawdown = peak - cumulative_pnl
                    max_drawdown = max(max_drawdown, drawdown)
                
                # Calculate Sharpe ratio (simplified)
                if len(pnl_history) > 1:
                    import statistics
                    sharpe_ratio = statistics.mean(pnl_history) / statistics.stdev(pnl_history) if statistics.stdev(pnl_history) > 0 else 0
                else:
                    sharpe_ratio = 0
                
                # Calculate profit factor
                winning_trades = [pnl for pnl in pnl_history if pnl > 0]
                losing_trades = [pnl for pnl in pnl_history if pnl < 0]
                
                gross_profit = sum(winning_trades) if winning_trades else 0
                gross_loss = abs(sum(losing_trades)) if losing_trades else 0
                profit_factor = gross_profit / gross_loss if gross_loss > 0 else float('inf')
                
                # Store metrics in database
                cursor.execute("""
                    INSERT INTO performance_metrics 
                    (instrument, period_start, period_end, total_signals, total_trades,
                     correct_trades, win_rate, avg_pnl_percent, total_pnl_percent,
                     avg_holding_period, max_drawdown, sharpe_ratio, profit_factor)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (instrument, start_date, datetime.now(), 0, total_trades,
                      correct_trades, win_rate, avg_pnl, total_pnl, avg_holding,
                      max_drawdown, sharpe_ratio, profit_factor))
                
                conn.commit()
                
                return {
                    'instrument': instrument,
                    'period_days': period_days,
                    'total_trades': total_trades,
                    'correct_trades': correct_trades,
                    'win_rate': win_rate,
                    'avg_pnl_percent': avg_pnl,
                    'total_pnl_percent': total_pnl,
                    'avg_holding_period_hours': avg_holding,
                    'max_win': max_win,
                    'max_loss': max_loss,
                    'max_drawdown': max_drawdown,
                    'sharpe_ratio': sharpe_ratio,
                    'profit_factor': profit_factor,
                    'avg_max_favorable_move': avg_favorable,
                    'avg_max_adverse_move': avg_adverse
                }
                
        except Exception as e:
            logger.error(f"Error calculating performance metrics: {e}")
            return {'error': str(e)}
    
    def get_price_data(self, instrument: str, timeframe: str, 
                      start_date: datetime, end_date: datetime) -> List[Dict]:
        """Get price data for a specific instrument and timeframe"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT timestamp, open_price, high_price, low_price, close_price, volume
                    FROM price_data 
                    WHERE instrument = ? AND timeframe = ? 
                    AND timestamp BETWEEN ? AND ?
                    ORDER BY timestamp
                """, (instrument, timeframe, start_date, end_date))
                
                columns = ['timestamp', 'open', 'high', 'low', 'close', 'volume']
                return [dict(zip(columns, row)) for row in cursor.fetchall()]
        except Exception as e:
            logger.error(f"Error getting price data: {e}")
            return []
    
    def get_signals(self, instrument: str = None, start_date: datetime = None, 
                   end_date: datetime = None) -> List[Dict]:
        """Get bias signals with optional filtering"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                query = "SELECT * FROM bias_signals WHERE 1=1"
                params = []
                
                if instrument:
                    query += " AND instrument = ?"
                    params.append(instrument)
                
                if start_date:
                    query += " AND signal_date >= ?"
                    params.append(start_date)
                
                if end_date:
                    query += " AND signal_date <= ?"
                    params.append(end_date)
                
                query += " ORDER BY signal_date DESC"
                
                cursor.execute(query, params)
                
                columns = [desc[0] for desc in cursor.description]
                results = []
                
                for row in cursor.fetchall():
                    result = dict(zip(columns, row))
                    # Parse JSON fields
                    if result['reasons']:
                        result['reasons'] = json.loads(result['reasons'])
                    if result['recommendation']:
                        result['recommendation'] = json.loads(result['recommendation'])
                    results.append(result)
                
                return results
        except Exception as e:
            logger.error(f"Error getting signals: {e}")
            return []
    
    def get_trade_performance(self, instrument: str = None, 
                            start_date: datetime = None) -> Dict:
        """Get trade performance statistics"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                query = """
                    SELECT COUNT(*) as total_trades,
                           SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END) as correct_trades,
                           AVG(pnl_percent) as avg_pnl,
                           SUM(pnl_percent) as total_pnl
                    FROM trade_ledger 
                    WHERE trade_status = 'closed'
                """
                params = []
                
                if instrument:
                    query += " AND instrument = ?"
                    params.append(instrument)
                
                if start_date:
                    query += " AND entry_date >= ?"
                    params.append(start_date)
                
                cursor.execute(query, params)
                result = cursor.fetchone()
                
                if result and result[0] > 0:
                    total_trades, correct_trades, avg_pnl, total_pnl = result
                    win_rate = (correct_trades / total_trades) * 100 if total_trades > 0 else 0
                    
                    return {
                        'total_trades': total_trades,
                        'correct_trades': correct_trades,
                        'win_rate': win_rate,
                        'avg_pnl': avg_pnl,
                        'total_pnl': total_pnl
                    }
                else:
                    return {
                        'total_trades': 0,
                        'correct_trades': 0,
                        'win_rate': 0,
                        'avg_pnl': 0,
                        'total_pnl': 0
                    }
        except Exception as e:
            logger.error(f"Error getting trade performance: {e}")
            return {}
    
    def get_open_trades(self) -> List[Dict]:
        """Get all open trades"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT t.*, s.bias, s.confidence 
                    FROM trade_ledger t
                    JOIN bias_signals s ON t.signal_id = s.id
                    WHERE t.trade_status = 'open'
                    ORDER BY t.entry_date
                """)
                
                columns = [desc[0] for desc in cursor.description]
                return [dict(zip(columns, row)) for row in cursor.fetchall()]
        except Exception as e:
            logger.error(f"Error getting open trades: {e}")
            return []
    
    def cleanup_old_data(self, days_to_keep: int = 365):
        """Clean up old data to keep database size manageable"""
        try:
            cutoff_date = datetime.now() - timedelta(days=days_to_keep)
            
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                # Delete old price data
                cursor.execute("""
                    DELETE FROM price_data WHERE timestamp < ?
                """, (cutoff_date,))
                
                # Delete old signals (keep trades for performance analysis)
                cursor.execute("""
                    DELETE FROM bias_signals WHERE signal_date < ?
                """, (cutoff_date,))
                
                conn.commit()
                logger.info(f"Cleaned up data older than {days_to_keep} days")
        except Exception as e:
            logger.error(f"Error cleaning up old data: {e}")
