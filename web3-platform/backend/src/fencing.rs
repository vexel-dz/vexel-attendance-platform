//! LAN fencing: subnet allow-lists for check-ins and LAN-only URL policy for
//! SSO / ERP integrations (they must never point at the public internet).

pub fn client_ip(headers: &axum::http::HeaderMap) -> String {
    if let Some(real) = headers.get("x-real-ip").and_then(|v| v.to_str().ok()) {
        return real.trim().to_string();
    }
    if let Some(fwd) = headers.get("x-forwarded-for").and_then(|v| v.to_str().ok()) {
        if let Some(first) = fwd.split(',').next() {
            return first.trim().to_string();
        }
    }
    "unknown".to_string()
}

fn parse_cidr(cidr: &str) -> Option<(u32, u32)> {
    let (addr, bits) = cidr.split_once('/')?;
    let ip: std::net::Ipv4Addr = addr.trim().parse().ok()?;
    let bits: u32 = bits.trim().parse().ok()?;
    if bits > 32 {
        return None;
    }
    let mask = if bits == 0 { 0 } else { u32::MAX << (32 - bits) };
    Some((u32::from(ip) & mask, mask))
}

/// Empty allow-list = no restriction (documented default).
pub fn ip_allowed(ip: &str, allowed_cidrs: &[String]) -> bool {
    if allowed_cidrs.is_empty() {
        return true;
    }
    let Ok(addr) = ip.trim().parse::<std::net::Ipv4Addr>() else {
        return false;
    };
    let value = u32::from(addr);
    allowed_cidrs
        .iter()
        .filter_map(|c| parse_cidr(c))
        .any(|(network, mask)| value & mask == network)
}

/// True when the URL host is a private LAN address, localhost or a LAN
/// hostname - used to keep SSO/ERP endpoints local. `allow_public` overrides.
pub fn is_lan_url(url: &str, lan_domain: &str, allow_public: bool) -> bool {
    if allow_public {
        return true;
    }
    let Some((_, rest)) = url.split_once("://") else {
        return false;
    };
    let host_port = rest.split('/').next().unwrap_or("");
    let host = host_port.split(':').next().unwrap_or("").to_lowercase();
    if host.is_empty() {
        return false;
    }
    if host == "localhost" || host.ends_with(".local") || host.ends_with(".lan") {
        return true;
    }
    if !lan_domain.is_empty() && (host == lan_domain || host.ends_with(&format!(".{lan_domain}"))) {
        return true;
    }
    if let Ok(ip) = host.parse::<std::net::IpAddr>() {
        return match ip {
            std::net::IpAddr::V4(v4) => v4.is_private() || v4.is_loopback(),
            std::net::IpAddr::V6(v6) => v6.is_loopback(),
        };
    }
    false
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn subnet_fencing() {
        let allowed = vec!["10.10.10.0/24".to_string(), "192.168.1.0/24".to_string()];
        assert!(ip_allowed("10.10.10.50", &allowed));
        assert!(ip_allowed("192.168.1.7", &allowed));
        assert!(!ip_allowed("8.8.8.8", &allowed));
        assert!(!ip_allowed("unknown", &allowed));
        // empty list means unrestricted
        assert!(ip_allowed("8.8.8.8", &[]));
    }

    #[test]
    fn lan_url_policy() {
        assert!(is_lan_url("http://10.10.10.50:8000", "vexel-soft.dz", false));
        assert!(is_lan_url("http://casdoor.vexel-soft.dz", "vexel-soft.dz", false));
        assert!(is_lan_url("http://localhost:9000", "vexel-soft.dz", false));
        assert!(!is_lan_url("https://casdoor.example.com", "vexel-soft.dz", false));
        assert!(!is_lan_url("https://api.dolibarr.org", "vexel-soft.dz", false));
        // explicit override for unusual setups
        assert!(is_lan_url("https://casdoor.example.com", "vexel-soft.dz", true));
    }
}
