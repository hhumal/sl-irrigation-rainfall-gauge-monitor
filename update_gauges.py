import requests
import pandas as pd
import os
import re

# --- Configuration ---
DASHBOARD_ID = "2cffe83c9ff5497d97375498bdf3ff38"
TARGET_LAYER_NAME = "gauges 2 view"
# Put all CSVs inside a dedicated folder
OUTPUT_DIR = "./Gauge_Data"

# Ensure output directory exists
os.makedirs(OUTPUT_DIR, exist_ok=True)

def find_layer_url():
    """Step 1: Finds the direct URL for the specific layer data."""
    base_url = "https://slirrigation.maps.arcgis.com"
    data_url = f"{base_url}/sharing/rest/content/items/{DASHBOARD_ID}/data?f=json"
    
    # Get dashboard data
    response = requests.get(data_url).json()
    
    # Extract all Web Map item IDs from the dashboard
    webmap_ids = []
    def extract_ids(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k == 'itemId' and isinstance(v, str) and len(v) == 32:
                    webmap_ids.append(v)
                else:
                    extract_ids(v)
        elif isinstance(obj, list):
            for item in obj:
                extract_ids(item)
                
    extract_ids(response)
    
    # Check each Web Map to find our target layer
    print("Scanning for layers...")
    for item_id in set(webmap_ids):
        if item_id == DASHBOARD_ID: continue
            
        map_data_url = f"{base_url}/sharing/rest/content/items/{item_id}/data?f=json"
        map_data = requests.get(map_data_url).json()
        
        layers = map_data.get('operationalLayers', []) + map_data.get('tables', [])
        for layer in layers:
            title = layer.get('title', '')
            print(f" - Found layer: {title}")
            
            if TARGET_LAYER_NAME.lower() in title.lower():
                url = layer.get('url')
                print(f"\n✅ Target layer '{TARGET_LAYER_NAME}' found!")
                print(f"URL: {url}")
                return url
                
    print(f"\n❌ Could not find layer containing: '{TARGET_LAYER_NAME}'")
    return None

def download_gauge_data(service_url):
    """Step 2: Downloads all records from the layer."""
    query_url = f"{service_url}/query"
    all_records = []
    offset = 0
    batch_size = 1000
    
    print("\nDownloading data...")
    while True:
        params = {
            'where': '1=1',
            'outFields': '*',
            'f': 'json',
            'resultOffset': offset,
            'resultRecordCount': batch_size
        }
        
        response = requests.get(query_url, params=params).json()
        features = response.get('features', [])
        
        if not features:
            break
            
        for f in features:
            # Combine attributes and geometry into one dictionary
            row_data = f.get('attributes', {})
            geom = f.get('geometry', {})
            if 'x' in geom and 'y' in geom:
                row_data['longitude'] = geom['x']
                row_data['latitude'] = geom['y']
                
            all_records.append(row_data)
            
        if len(features) < batch_size:
            break # Reached the end
            
        offset += batch_size
        
    print(f"✅ Downloaded {len(all_records)} total records.")
    return all_records

def save_to_individual_csvs(records):
    """Step 3: Groups data by gauge and saves/updates the CSV files."""
    if not records:
        print("No records to save.")
        return
        
    # Group records by gauge name
    grouped_data = {}
    for row in records:
        # Try to find the name of the gauge
        gauge_name = row.get('gauge') or row.get('Gauge') or row.get('GAUGE') or row.get('station_name') or row.get('Name') or row.get('STATION_NAME') or "Unknown_Gauge"
        
        # Clean the name so it's safe to use as a file name
        safe_name = re.sub(r'[^\w\s-]', '', str(gauge_name)).strip().replace(' ', '_')
        
        if safe_name not in grouped_data:
            grouped_data[safe_name] = []
        grouped_data[safe_name].append(row)
        
    # Save each group to its own CSV
    print("\nUpdating CSV files...")
    for safe_name, rows in grouped_data.items():
        # Name the file exactly after the gauge
        filename = f"{safe_name}.csv"
        filepath = os.path.join(OUTPUT_DIR, filename)
        
        # Convert new data to DataFrame
        new_df = pd.DataFrame(rows)
        
        # Fix timestamp formatting and convert to Sri Lanka Time
        for col in new_df.columns:
            if 'date' in col.lower() or 'time' in col.lower() or col.lower() == 'last_edit':
                try:
                    # ArcGIS timestamps are in UTC milliseconds
                    dt_series = pd.to_datetime(new_df[col], unit='ms')
                    # Convert to Sri Lanka Time (Asia/Colombo) and drop the tz indicator for clean saving
                    new_df[col] = dt_series.dt.tz_localize('UTC').dt.tz_convert('Asia/Colombo').dt.tz_localize(None)
                except Exception:
                    pass
        
        # Check if we need to update an existing file, or create a new one
        if os.path.exists(filepath):
            existing_df = pd.read_csv(filepath)
            
            # Match datetime columns for accurate comparison
            for col in existing_df.columns:
                if col in new_df.columns and pd.api.types.is_datetime64_any_dtype(new_df[col]):
                    try:
                        existing_df[col] = pd.to_datetime(existing_df[col])
                    except:
                        pass
                        
            # Combine old and new, then drop duplicates
            combined_df = pd.concat([existing_df, new_df])
            
            # Find column names (case-insensitive)
            creation_date_col = next((col for col in combined_df.columns if col.lower() == 'creationdate'), None)
            obj_id_col = next((col for col in combined_df.columns if col.lower() == 'objectid'), None)
            
            # Deduplicate by Time (CreationDate) first, fallback to ObjectID, then all columns
            if creation_date_col:
                combined_df = combined_df.drop_duplicates(subset=[creation_date_col], keep='last')
            elif obj_id_col:
                combined_df = combined_df.drop_duplicates(subset=[obj_id_col], keep='last')
            else:
                combined_df = combined_df.drop_duplicates(keep='last')
                
            # Sort by CreationDate (case-insensitive check)
            if creation_date_col:
                combined_df = combined_df.sort_values(by=creation_date_col)
                
            combined_df.to_csv(filepath, index=False)
            new_rows = len(combined_df) - len(existing_df)
            print(f" -> Updated {filename} (Added {new_rows} new rows. Total: {len(combined_df)})")
        else:
            # File doesn't exist, just save the new data
            
            # Find column names for new data
            creation_date_col = next((col for col in new_df.columns if col.lower() == 'creationdate'), None)
            obj_id_col = next((col for col in new_df.columns if col.lower() == 'objectid'), None)
            
            # Deduplicate new data by time as well
            if creation_date_col:
                new_df = new_df.drop_duplicates(subset=[creation_date_col], keep='last')
            elif obj_id_col:
                new_df = new_df.drop_duplicates(subset=[obj_id_col], keep='last')
            else:
                new_df = new_df.drop_duplicates(keep='last')
            
            # Sort by CreationDate before saving
            if creation_date_col:
                new_df = new_df.sort_values(by=creation_date_col)
                
            new_df.to_csv(filepath, index=False)
            print(f" -> Created {filename} ({len(new_df)} rows)")

# --- Main Execution block ---
if __name__ == "__main__":
    layer_url = find_layer_url()
    
    if layer_url:
        data = download_gauge_data(layer_url)
        save_to_individual_csvs(data)
        print("\n🎉 All done!")
    else:
        print("\n⚠️ Script stopped because the target layer wasn't found.")
