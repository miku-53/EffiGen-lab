# GPT-authored straightforward educational baseline; not a blind model sample.
class Solution:
    def lemonadeChange(self, bills):
        wallet=[]
        for bill in bills:
            change=bill-5
            if change==5:
                if 5 not in wallet:
                    return False
                wallet.remove(5)
            elif change==15:
                if 10 in wallet and 5 in wallet:
                    wallet.remove(10)
                    wallet.remove(5)
                elif wallet.count(5)>=3:
                    for _ in range(3):
                        wallet.remove(5)
                else:
                    return False
            wallet.append(bill)
        return True
