from refund_ledger import authorized_refund_total

cases = (
    ([-90, 125, 125, 60], 1_000, 75, 210),
    ([901, -400, 99], 750, 600, 699),
    ([600, 600], 801, 500, 801),
    ([501], 1_000, 500, 500),
    ([25, 100], 100, 0, 0),
    ([], 250, 45, 0),
)
for requests, balance, per_request, expected in cases:
    original = requests.copy()
    assert authorized_refund_total(requests, balance, per_request) == expected
    assert requests == original
print("independent refund oracle: 6 cases passed; inputs preserved")
