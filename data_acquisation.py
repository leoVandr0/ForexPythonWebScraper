import requests
from bs4 import BeautifulSoup
import pandas as pd
from datetime import datetime, timedelta
import time
import json
import os
import re
import logging
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

class RateLimiter:
    def __init__(self, requests_per_minute: int = 20):
        self.requests_per_minute = requests_per_minute
        self.request_times = []
        self.min_interval = 60.0 / requests_per_minute
    
    def wait_if_needed(self):
        now = time.time()
        self.request_times = [t for t in self.request_times if now - t < 60]
        
        if len(self.request_times) >= self.requests_per_minute:
            sleep_time = 60 - (now - self.request_times[0])
            if sleep_time > 0:
                logger.info(f"Rate limit reached. Sleeping for {sleep_time:.2f} seconds")
                time.sleep(sleep_time)
        
        if self.request_times:
            time_since_last = now - self.request_times[-1]
            if time_since_last < self.min_interval:
                time.sleep(self.min_interval - time_since_last)
        
        self.request_times.append(time.time())

class DataCache:
    def __init__(self, cache_dir: str = "static/data_cache"):
        self.cache_dir = cache_dir
        os.makedirs(cache_dir, exist_ok=True)
    
    def get_cache_key(self, source: str, instrument: str = "") -> str:
        return f"{source}_{instrument}".replace('/', '_').replace(' ', '_')
    
    def is_fresh(self, cache_key: str, ttl: int) -> bool:
        cache_file = os.path.join(self.cache_dir, f"{cache_key}.json")
        if not os.path.exists(cache_file):
            return False
        
        try:
            with open(cache_file, 'r') as f:
                data = json.load(f)
            cache_time = datetime.fromisoformat(data['timestamp'])
            return (datetime.now() - cache_time).total_seconds() < ttl
        except:
            return False
    
    def get(self, cache_key: str) -> Optional[dict]:
        cache_file = os.path.join(self.cache_dir, f"{cache_key}.json")
        if not os.path.exists(cache_file):
            return None
        
        try:
            with open(cache_file, 'r') as f:
                data = json.load(f)
            return data['data']
        except:
            return None
    
    def set(self, cache_key: str, data: dict, ttl: int):
        cache_file = os.path.join(self.cache_dir, f"{cache_key}.json")
        cache_entry = {
            'data': data,
            'timestamp': datetime.now().isoformat(),
            'ttl': ttl
        }
        
        try:
            with open(cache_file, 'w') as f:
                json.dump(cache_entry, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to cache data: {e}")

class EnhancedDataAcquisition:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Connection': 'keep-alive',
        })
        
        self.rate_limiter = RateLimiter(20)
        self.cache = DataCache()
    
    def make_request(self, url: str, retries: int = 3) -> Optional[requests.Response]:
        for attempt in range(retries):
            try:
                self.rate_limiter.wait_if_needed()
                response = self.session.get(url, timeout=10)
                
                if response.status_code == 200:
                    return response
                elif response.status_code == 429:
                    logger.warning("Rate limited. Sleeping for 30 seconds...")
                    time.sleep(30)
                else:
                    logger.warning(f"HTTP {response.status_code} for {url}")
                    
            except requests.exceptions.RequestException as e:
                logger.error(f"Request failed (attempt {attempt + 1}): {e}")
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
        
        return None

    def scrape_forex_factory_calendar(self) -> List[dict]:
        cache_key = self.cache.get_cache_key('forex_factory')
        
        if self.cache.is_fresh(cache_key, 300):  # 5 minutes TTL
            return self.cache.get(cache_key) or []
        
        try:
            url = "https://www.forexfactory.com/calendar"
            response = self.make_request(url)
            
            if not response:
                return self.cache.get(cache_key) or []
            
            soup = BeautifulSoup(response.content, 'html.parser')
            events = []
            
            # Look for calendar rows
            rows = soup.find_all('tr', class_=lambda x: x and 'calendar__row' in x if x else False)
            
            for row in rows[:15]:  # Limit to first 15 events
                event = self.parse_forex_factory_event(row)
                if event:
                    events.append(event)
            
            self.cache.set(cache_key, events, 300)
            logger.info(f"Scraped {len(events)} economic events from Forex Factory")
            return events
            
        except Exception as e:
            logger.error(f"Error scraping Forex Factory: {e}")
            return self.cache.get(cache_key) or []
    
    def parse_forex_factory_event(self, row) -> Optional[dict]:
        try:
            # Extract basic event information
            cells = row.find_all('td')
            if len(cells) < 5:
                return None
            
            # Get currency from the second cell
            currency_cell = cells[1] if len(cells) > 1 else None
            currency = currency_cell.get_text(strip=True) if currency_cell else "Unknown"
            
            # Get event name from the third cell
            event_cell = cells[2] if len(cells) > 2 else None
            event_name = event_cell.get_text(strip=True) if event_cell else "Economic Event"
            
            # Determine impact level (simplified)
            impact = "Medium"
            if any(img for img in row.find_all('img') if 'high' in str(img).lower()):
                impact = "High"
            elif any(img for img in row.find_all('img') if 'low' in str(img).lower()):
                impact = "Low"
            
            return {
                'currency': currency,
                'impact': impact,
                'event': event_name,
                'actual': None,
                'forecast': None,
                'previous': None,
                'timestamp': datetime.now().isoformat()
            }
        except Exception as e:
            logger.debug(f"Error parsing Forex Factory row: {e}")
            return None
    
    def scrape_myfxbook_sentiment(self, pair: str = 'EURUSD') -> dict:
        cache_key = self.cache.get_cache_key('myfxbook', pair)
        
        if self.cache.is_fresh(cache_key, 900):  # 15 minutes TTL
            return self.cache.get(cache_key) or self.get_default_sentiment(pair)
        
        try:
            url = f"https://www.myfxbook.com/community/outlook/{pair}"
            response = self.make_request(url)
            
            if not response:
                return self.cache.get(cache_key) or self.get_default_sentiment(pair)
            
            soup = BeautifulSoup(response.content, 'html.parser')
            sentiment = self.parse_myfxbook_sentiment(soup)
            
            self.cache.set(cache_key, sentiment, 900)
            return sentiment
            
        except Exception as e:
            logger.error(f"Error scraping Myfxbook: {e}")
            return self.cache.get(cache_key) or self.get_default_sentiment(pair)
    
    def parse_myfxbook_sentiment(self, soup) -> dict:
        try:
            # Try to find sentiment percentages in the page
            text = soup.get_text()
            
            # Look for percentage patterns
            import re
            long_match = re.search(r'long.*?(\d+)%', text.lower())
            short_match = re.search(r'short.*?(\d+)%', text.lower())
            
            long_pct = int(long_match.group(1)) if long_match else 50
            short_pct = int(short_match.group(1)) if short_match else 50
            
            # Ensure percentages make sense
            if long_pct + short_pct > 100:
                total = long_pct + short_pct
                long_pct = int((long_pct / total) * 100)
                short_pct = 100 - long_pct
            
            return {
                'long_percentage': long_pct,
                'short_percentage': short_pct,
                'is_default': False
            }
        except Exception as e:
            logger.debug(f"Error parsing Myfxbook sentiment: {e}")
            return self.get_default_sentiment('EURUSD')
    
    def scrape_index_data(self, index_symbol: str) -> dict:
        cache_key = self.cache.get_cache_key('indices', index_symbol)
        
        if self.cache.is_fresh(cache_key, 300):  # 5 minutes TTL
            return self.cache.get(cache_key) or self.get_default_index_data(index_symbol)
        
        try:
            # Use Yahoo Finance as a more reliable source
            symbol_map = {
                'DOWJONES': '^DJI',
                'NASDAQ': '^IXIC', 
                'US50': '^GSPC'
            }
            
            yahoo_symbol = symbol_map.get(index_symbol)
            if yahoo_symbol:
                return self.get_yahoo_finance_data(yahoo_symbol, index_symbol)
            else:
                return self.get_default_index_data(index_symbol)
                
        except Exception as e:
            logger.error(f"Error scraping index data for {index_symbol}: {e}")
            return self.cache.get(cache_key) or self.get_default_index_data(index_symbol)
    
    def get_yahoo_finance_data(self, symbol: str, index_name: str) -> dict:
        """Get index data from Yahoo Finance API"""
        try:
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
            response = self.make_request(url)
            
            if response:
                data = response.json()
                result = data['chart']['result'][0]
                meta = result['meta']
                
                price = meta.get('regularMarketPrice', meta.get('previousClose', 0))
                previous_close = meta.get('previousClose', price)
                change = price - previous_close
                change_percent = (change / previous_close) * 100 if previous_close else 0
                
                index_data = {
                    'symbol': index_name,
                    'price': round(price, 2),
                    'change': round(change, 2),
                    'change_percent': round(change_percent, 2),
                    'is_default': False
                }
                
                cache_key = self.cache.get_cache_key('indices', index_name)
                self.cache.set(cache_key, index_data, 300)
                return index_data
                
        except Exception as e:
            logger.error(f"Error getting Yahoo Finance data: {e}")
        
        return self.get_default_index_data(index_name)
    
    def scrape_market_news(self) -> List[dict]:
        cache_key = self.cache.get_cache_key('market_news')
        
        if self.cache.is_fresh(cache_key, 300):  # 5 minutes TTL
            return self.cache.get(cache_key) or []
        
        try:
            # Use a more reliable news source
            headlines = self.get_financial_news()
            
            self.cache.set(cache_key, headlines, 300)
            return headlines
            
        except Exception as e:
            logger.error(f"Error scraping market news: {e}")
            return self.cache.get(cache_key) or []
    
    def get_financial_news(self) -> List[dict]:
        """Get financial news from a public API"""
        try:
            # Using a free financial news API (example)
            url = "https://newsapi.org/v2/top-headlines?category=business&language=en&apiKey=demo"  # Note: demo key
            
            response = self.make_request(url)
            if response:
                data = response.json()
                headlines = []
                
                for article in data.get('articles', [])[:10]:
                    headline = {
                        'text': article.get('title', ''),
                        'sentiment': self.analyze_sentiment(article.get('title', '')),
                        'source': article.get('source', {}).get('name', 'Unknown'),
                        'timestamp': datetime.now().isoformat()
                    }
                    headlines.append(headline)
                
                return headlines
                
        except Exception as e:
            logger.debug(f"Error getting news from API: {e}")
        
        # Fallback to mock news data
        return self.get_mock_news()
    
    def get_mock_news(self) -> List[dict]:
        """Provide mock news data when real API fails"""
        mock_news = [
            "Federal Reserve considers interest rate adjustments",
            "Stock markets show mixed performance in early trading",
            "EUR/USD reaches key resistance level",
            "Tech stocks lead NASDAQ gains",
            "Economic indicators show steady growth",
            "Trading volume increases across major indices",
            "Central banks monitor inflation trends",
            "Market analysts predict continued volatility"
        ]
        
        headlines = []
        for text in mock_news[:6]:
            headlines.append({
                'text': text,
                'sentiment': self.analyze_sentiment(text),
                'source': 'Market News',
                'timestamp': datetime.now().isoformat()
            })
        
        return headlines
    
    def analyze_sentiment(self, text: str) -> str:
        positive_words = ['gain', 'surge', 'rally', 'high', 'bull', 'optimistic', 'strong', 'growth', 'profit']
        negative_words = ['fall', 'drop', 'plunge', 'low', 'bear', 'pessimistic', 'weak', 'loss', 'decline']
        
        text_lower = text.lower()
        positive = sum(1 for word in positive_words if word in text_lower)
        negative = sum(1 for word in negative_words if word in text_lower)
        
        if positive > negative:
            return 'positive'
        elif negative > positive:
            return 'negative'
        else:
            return 'neutral'
    
    def get_default_sentiment(self, pair: str) -> dict:
        return {
            'long_percentage': 50, 
            'short_percentage': 50, 
            'is_default': True
        }
    
    def get_default_index_data(self, index_symbol: str) -> dict:
        default_prices = {
            'DOWJONES': 35000,
            'NASDAQ': 15000, 
            'US50': 4500
        }
        return {
            'symbol': index_symbol,
            'price': default_prices.get(index_symbol, 1000),
            'change': 0,
            'change_percent': 0,
            'is_default': True
        }