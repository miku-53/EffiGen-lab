# GPT-authored refinement after inspecting saved baseline profile feedback.
class Solution:
    def coinChange(self, coins, amount):
        unreachable=amount+1
        best=[0]+[unreachable]*amount
        for coin in coins:
            for value in range(coin,amount+1):
                candidate=best[value-coin]+1
                if candidate<best[value]:
                    best[value]=candidate
        return -1 if best[-1]==unreachable else best[-1]
