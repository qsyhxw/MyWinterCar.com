import os
import datetime
from pathlib import Path
import xml.etree.ElementTree as ET

base_url = 'https://mywintercar.com'
root_path = Path(__file__).resolve().parent

ignore = {'guia.html', '404.html'}
old_dates = {}
if (root_path / 'sitemap.xml').exists():
    for item in ET.parse(root_path / 'sitemap.xml').getroot():
        values = {child.tag.rsplit('}', 1)[-1]: child.text for child in item}
        old_dates[values.get('loc')] = values.get('lastmod')
current_date = datetime.datetime.now().strftime('%Y-%m-%d')

priorities = {
    '/': '1.0',
    '/wiki': '0.9',
    '/guides': '0.9',
    '/car-build-guide': '0.9',
    '/drift-boss/': '0.9',
    '/hardpack-rally/': '0.9',
    '/realistic-truck-simulator/': '0.9',
    '/drive-an-uber/': '0.9',
    '/about': '0.5',
    '/contact': '0.5',
    '/drift-boss/about/': '0.5',
    '/drift-boss/contact/': '0.5',
    '/hardpack-rally/about/': '0.5',
    '/hardpack-rally/contact/': '0.5',
    '/realistic-truck-simulator/about/': '0.5',
    '/realistic-truck-simulator/contact/': '0.5',
    '/drive-an-uber/about/': '0.5',
    '/drive-an-uber/contact/': '0.5',
    '/faq': '0.6'
}

urls = []
for file in sorted(os.listdir(root_path)):
    if file.endswith('.html') and file not in ignore:
        name = file[:-5]
        if name == 'index':
            loc_path = '/'
            loc_full = base_url + '/'
        else:
            loc_path = '/' + name
            loc_full = base_url + loc_path
        priority = priorities.get(loc_path, '0.8')
        changefreq = 'monthly' if priority in ('0.5', '0.6') else ('daily' if priority == '1.0' else 'weekly')
        urls.append({
            'loc': loc_full,
            'lastmod': old_dates.get(loc_full) or current_date,
            'changefreq': changefreq,
            'priority': priority
        })

# Include directory-style hub subpages (e.g. drift-boss/**/index.html, xtreme-city-drifting/**/index.html)
for sub_dir in ['drift-boss', 'xtreme-city-drifting', 'hardpack-rally', 'realistic-truck-simulator', 'drive-an-uber']:
    hub_root = root_path / sub_dir
    if hub_root.is_dir():
        for idx_file in sorted(hub_root.rglob('index.html')):
            rel_dir = idx_file.parent.relative_to(root_path).as_posix()
            loc_path = '/' + rel_dir.strip('/') + '/'
            loc_full = base_url + loc_path
            priority = priorities.get(loc_path, '0.8')
            changefreq = 'monthly' if priority in ('0.5', '0.6') else 'weekly'
            urls.append({
                'loc': loc_full,
                'lastmod': old_dates.get(loc_full) or current_date,
                'changefreq': changefreq,
                'priority': priority
            })

urls.sort(key=lambda x: x['priority'], reverse=True)

with open(root_path / 'sitemap.xml', 'w', encoding='utf-8', newline='\n') as f:
    f.write('<?xml version="1.0" encoding="UTF-8"?>\n')
    f.write('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n\n')
    for u in urls:
        f.write('  <url>\n')
        f.write(f'    <loc>{u["loc"]}</loc>\n')
        f.write(f'    <lastmod>{u["lastmod"]}</lastmod>\n')
        f.write(f'    <changefreq>{u["changefreq"]}</changefreq>\n')
        f.write(f'    <priority>{u["priority"]}</priority>\n')
        f.write('  </url>\n')
    f.write('\n</urlset>\n')

print('sitemap.xml updated with ' + str(len(urls)) + ' urls.')
